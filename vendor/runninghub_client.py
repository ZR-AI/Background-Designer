"""
RunningHub API 客户端封装
"""
import os
import json
import time
import requests
import logging
from typing import Optional

logger = logging.getLogger(__name__)

RUNNINGHUB_BASE = "https://www.runninghub.cn/openapi/v2"


class RunningHubClient:
    def __init__(self, api_key: str, workflow_id: str = ""):
        self.api_key = api_key
        self.workflow_id = workflow_id
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        })

    # ── 提交工作流任务 ──
    def submit_task(
        self,
        audio_file_ref: str,
        audio_url: str,
        start_image_url: str,
        segment_duration: int = 60,
        seg_index: int = 0,
        webhook_url: Optional[str] = None,
        instance_type: str = "default",
        use_personal_queue: bool = False,
        custom_prompt: str = "",
    ) -> dict:
        """
        提交 InfiniteTalk 工作流任务
        
        参数:
            audio_file_ref: RunningHub 内部音频文件引用（upload_media 返回的 fileName）
            audio_url: 音频的外部访问 URL（备用）
            start_image_url: 首帧图片 URL（第一段=用户上传，后续段=上一段尾帧）
            segment_duration: 该片段的音频时长（秒），用于覆盖 AudioTrim
            seg_index: 片段序号（从0开始），用于循环提示词
            webhook_url: 回调地址
            custom_prompt: 自定义提示词，不为空时替代默认循环提示词
        """
        if not self.workflow_id:
            raise ValueError("workflow_id 未设置")

        # 提示词（优先用自定义，否则循环默认）
        if custom_prompt:
            prompt = custom_prompt
        else:
            prompt = "一位人物在说话"

        # 构建 nodeInfoList - 覆盖工作流中的关键节点参数
        node_info_list = [
            {
                "nodeId": 48,
                "fieldName": "audio",
                "fieldType": "file",
                "fieldValue": audio_file_ref,
            },
            {
                "nodeId": 35,
                "fieldName": "image",
                "fieldType": "file",
                "fieldValue": start_image_url,
            },
            # 覆盖 AudioTrim end_time = 片段时长（秒）
            {
                "nodeId": 49,
                "fieldName": "end_time",
                "fieldType": "number",
                "fieldValue": segment_duration,
            },
            # 覆盖提示词（循环 3 组动作描述）
            {
                "nodeId": 105,
                "fieldName": "text",
                "fieldType": "string",
                "fieldValue": prompt,
            },
        ]

        payload = {
            "addMetadata": True,
            "nodeInfoList": node_info_list,
            "instanceType": instance_type,
            "usePersonalQueue": str(use_personal_queue).lower(),
        }
        if webhook_url:
            payload["webhookUrl"] = webhook_url

        url = f"{RUNNINGHUB_BASE}/run/workflow/{self.workflow_id}"
        logger.info(f"提交任务: workflow={self.workflow_id}, audio={audio_url}")
        resp = self.session.post(url, json=payload)
        resp.raise_for_status()
        return resp.json()

    # ── 提交首帧参考生视频工作流（MiniMax H3 FL2VA / 情绪素材生成）──
    def submit_first_frame_video(
        self,
        image_ref: str,
        prompt: str,
        duration_seconds: float = 5.0,
        instance_type: str = "default",
        use_personal_queue: bool = False,
        webhook_url: Optional[str] = None,
        aspect_ratio: str = None,
        resized_width: int = None,
        resized_height: int = None,
    ) -> dict:
        """
        提交单张首帧参考图 + 提示词 生成视频的工作流任务。

        对应 MiniMax+H3+FL2VA 工作流:
          - node 4  LoadImage          → image (参考图)
          - node 7  RHMiniMaxH3FL2VAEncode → prompt (情绪提示词)
          - node 6  RHMiniMaxH3FL2VATarget → duration_seconds / aspect_ratio (时长/画幅)

        参数:
            image_ref: 参考图引用（upload_media 返回的 download_url）
            prompt: 情绪提示词（含 <Picture 1> 引用参考图）
            duration_seconds: 生成视频时长（秒）
            instance_type / use_personal_queue: 与 InfiniteTalk 一致
            webhook_url: 回调地址（可选）
            aspect_ratio: 画幅比例（如 "9:16"/"3:4"/"1:1"/"4:3"/"16:9"），按参考图比例自动选
        """
        if not self.workflow_id:
            raise ValueError("workflow_id 未设置")

        node_info_list = [
            {
                "nodeId": 4,
                "fieldName": "image",
                "fieldType": "file",
                "fieldValue": image_ref,
            },
            {
                "nodeId": 7,
                "fieldName": "prompt",
                "fieldType": "string",
                "fieldValue": prompt,
            },
        ]
        if duration_seconds and duration_seconds > 0:
            node_info_list.append({
                "nodeId": 6,
                "fieldName": "duration_seconds",
                "fieldType": "number",
                "fieldValue": float(duration_seconds),
            })
        if aspect_ratio:
            node_info_list.append({
                "nodeId": 6, "fieldName": "aspect_ratio",
                "fieldType": "string", "fieldValue": aspect_ratio,
            })
        if resized_width:
            node_info_list.append({
                "nodeId": 31, "fieldName": "width",
                "fieldType": "number", "fieldValue": int(resized_width),
            })
        if resized_height:
            node_info_list.append({
                "nodeId": 31, "fieldName": "height",
                "fieldType": "number", "fieldValue": int(resized_height),
            })

        payload = {
            "addMetadata": True,
            "nodeInfoList": node_info_list,
            "instanceType": instance_type,
            "usePersonalQueue": str(use_personal_queue).lower(),
        }
        if webhook_url:
            payload["webhookUrl"] = webhook_url

        url = f"{RUNNINGHUB_BASE}/run/workflow/{self.workflow_id}"
        logger.info(f"提交首帧参考生视频: workflow={self.workflow_id}, duration={duration_seconds}s")
        resp = self.session.post(url, json=payload)
        resp.raise_for_status()
        return resp.json()

    # ── 提交首尾帧生视频工作流（MiniMax H3 首尾帧 / 过渡段生成）──
    def submit_first_last_video(
        self,
        first_image_ref: str,
        last_image_ref: str,
        prompt: str,
        duration_seconds: float = 5.0,
        instance_type: str = "default",
        use_personal_queue: bool = False,
        webhook_url: Optional[str] = None,
    ) -> dict:
        """
        提交"上一段尾帧 + 下一段首帧"作为首尾帧生成过渡视频的工作流任务。

        对应 minimaxH3 开源版首尾帧工作流:
          - node 39 LoadImage → image (首帧参考图)
          - node 38 LoadImage → image (尾帧参考图)
          - node 25 PrimitiveFloat → value (时长, 默认5s)
          - node 34 MiniMaxH3ImageToVideo → prompt (提示词)
        """
        if not self.workflow_id:
            raise ValueError("workflow_id 未设置")

        node_info_list = [
            {"nodeId": 39, "fieldName": "image", "fieldType": "file",
             "fieldValue": first_image_ref},
            {"nodeId": 38, "fieldName": "image", "fieldType": "file",
             "fieldValue": last_image_ref},
            {"nodeId": 25, "fieldName": "value", "fieldType": "number",
             "fieldValue": float(duration_seconds)},
            {"nodeId": 34, "fieldName": "prompt", "fieldType": "string",
             "fieldValue": prompt},
        ]

        payload = {
            "addMetadata": True,
            "nodeInfoList": node_info_list,
            "instanceType": instance_type,
            "usePersonalQueue": str(use_personal_queue).lower(),
        }
        if webhook_url:
            payload["webhookUrl"] = webhook_url

        url = f"{RUNNINGHUB_BASE}/run/workflow/{self.workflow_id}"
        logger.info(f"提交首尾帧生视频: workflow={self.workflow_id}, duration={duration_seconds}s")
        resp = self.session.post(url, json=payload)
        resp.raise_for_status()
        return resp.json()

    # ── 查询任务状态 ──
    def query_task(self, task_id: str) -> dict:
        url = f"{RUNNINGHUB_BASE}/query"
        resp = self.session.post(url, json={"taskId": task_id})
        resp.raise_for_status()
        return resp.json()

    # ── 轮询等待任务完成 ──
    def poll_task(
        self,
        task_id: str,
        poll_interval: float = 5.0,
        max_wait: float = 3600.0,
        progress_callback=None,
    ) -> dict:
        """轮询任务直到完成，返回最终结果"""
        waited = 0.0
        last_status = ""
        while waited < max_wait:
            result = self.query_task(task_id)
            status = result.get("status", "UNKNOWN")
            if status != last_status:
                logger.info(f"任务 {task_id} 状态: {status}")
                last_status = status
                if progress_callback:
                    progress_callback(status)

            if status in ("SUCCESS", "FAILED", "CANCELLED"):
                return result

            time.sleep(poll_interval)
            waited += poll_interval

            if progress_callback:
                progress_callback(f"RUNNING ({int(waited)}s)")

        raise TimeoutError(f"任务 {task_id} 超时 (>{max_wait}s)")

    # ── 上传媒体文件 ──
    def upload_media(self, file_path: str) -> dict:
        """上传本地文件到 RunningHub，返回完整响应 data"""
        url = f"{RUNNINGHUB_BASE}/media/upload/binary"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        with open(file_path, "rb") as f:
            files = {"file": (os.path.basename(file_path), f)}
            resp = requests.post(url, headers=headers, files=files)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"上传失败: {data.get('message', 'unknown')}")
        upload_data = data["data"]
        logger.info(f"上传成功: {file_path} -> download_url={upload_data.get('download_url')}, "
                     f"fileName={upload_data.get('fileName')}, type={upload_data.get('type')}")
        return upload_data

    # ── 下载结果文件 ──
    @staticmethod
    def download_file(url: str, save_path: str):
        """下载文件到本地"""
        resp = requests.get(url, stream=True)
        resp.raise_for_status()
        os.makedirs(os.path.dirname(save_path) or ".", exist_ok=True)
        with open(save_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)
        logger.info(f"下载完成: {save_path}")
    
    # ── 取消任务 ──
    def cancel_task(self, task_id: str) -> dict:
        """取消 RunningHub 上正在运行的任务"""
        url = "https://www.runninghub.cn/task/openapi/cancel"
        headers = {
            "Host": "www.runninghub.cn",
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {"apiKey": self.api_key, "taskId": task_id}
        resp = requests.post(url, json=payload, headers=headers, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        logger.info(f"取消任务 {task_id}: {data}")
        return data


# ════════════════════════════════════════════
#  ComfyUI 工作流直传（直接用工作流 JSON，无需发布 workflow id）
# ════════════════════════════════════════════
COMFRUN_BASE = "https://www.runninghub.cn/task/openapi"


def workflow_ui_to_api(workflow: dict) -> dict:
    """把 ComfyUI UI 格式工作流转成 API/prompt 格式。

    UI 格式: {"nodes":[{id,type,inputs:[{link 或 widget}],widgets_values}], "links":[[id,src,src_slot,dst,dst_slot,type]], ...}
    API 格式: {"<node_id>": {"class_type": "...", "inputs": {...}, "_meta": {...}}, ...}

    转换规则:
      - 连线输入(带 link): inputs[name] = [源节点id, 源slot]
      - widget 输入(带 widget): 按 widgets_values 顺序取值
    """
    nodes = {n.get("id"): n for n in workflow.get("nodes", [])}
    # links: [id, src_node, src_slot, dst_node, dst_slot, type]
    link_by_id = {}
    for l in workflow.get("links", []):
        link_by_id[l[0]] = (l[1], l[2])  # (src_node, src_slot)
    api = {}
    for nid, n in nodes.items():
        inputs = {}
        wv = n.get("widgets_values", []) or []
        widget_idx = 0
        for inp in n.get("inputs", []):
            if inp.get("link") is not None and inp["link"] in link_by_id:
                src_node, src_slot = link_by_id[inp["link"]]
                inputs[inp["name"]] = [str(src_node), src_slot]
            elif inp.get("widget"):
                wname = inp["widget"].get("name")
                if wname is not None and widget_idx < len(wv):
                    inputs[wname] = wv[widget_idx]
                    widget_idx += 1
        entry = {"class_type": n["type"], "inputs": inputs}
        if n.get("title"):
            entry["_meta"] = {"title": n["title"]}
        api[str(nid)] = entry
    return api


class ComfyWorkflowClient:
    """用工作流 JSON 直传的 RunningHub ComfyUI 客户端。

    接口与 v2 (run/workflow) 不同:
      - 上传:  POST /task/openapi/upload
      - 提交:  POST /task/openapi/create  (workflow 参数=完整 JSON)
      - 结果:  POST /task/openapi/outputs
    """

    def __init__(self, api_key: str):
        self.api_key = api_key

    def upload_media(self, file_path: str) -> dict:
        """上传媒体到 RunningHub, 返回 {"fileName": ..., "downloadUrl": ...}"""
        url = f"{COMFRUN_BASE}/upload"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        with open(file_path, "rb") as f:
            files = {"file": (os.path.basename(file_path), f)}
            data = {"apiKey": self.api_key}
            resp = requests.post(url, headers=headers, files=files, data=data, timeout=120)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"上传失败: {data.get('msg', 'unknown')}")
        info = data.get("data", {})
        logger.info(f"Comfy 上传成功: {file_path} -> fileName={info.get('fileName')}")
        return info

    def submit_workflow(self, workflow_json, node_info_list=None,
                        instance_type="default", use_personal_queue=False,
                        webhook_url=None, workflow_id="1"):
        """提交工作流, workflow_json 为 API 格式 dict。

        注意: /task/openapi/create 的必填参数为 apiKey + workflowId，
        即使传了 workflow(自定义 JSON) 会忽略 workflowId，仍须提供一个
        数值型(>0)的 workflowId 以满足后端校验。留空时用占位 "1"。
        node_info_list: [{nodeId, fieldName, fieldValue}, ...] 覆盖节点参数。
        """
        payload = {
            "apiKey": self.api_key,
            "workflowId": workflow_id or "1",
            "workflow": json.dumps(workflow_json, ensure_ascii=False),
            "instanceType": instance_type,
            "usePersonalQueue": use_personal_queue,
        }
        if node_info_list:
            payload["nodeInfoList"] = node_info_list
        if webhook_url:
            payload["webhookUrl"] = webhook_url
        url = f"{COMFRUN_BASE}/create"
        headers = {"Authorization": f"Bearer {self.api_key}",
                   "Content-Type": "application/json"}
        resp = requests.post(url, json=payload, headers=headers, timeout=60)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            code = data.get("code")
            msg = data.get("msg", "unknown")
            # 813=任务已排队, 804=任务运行中 → 已受理，视为成功（后续轮询）
            if code in (813, 804):
                return data.get("data") or {"taskId": data.get("data", {}).get("taskId")}
            raise RuntimeError(f"提交失败: {msg} | 响应: {str(data)[:300]}")
        return data.get("data", {})

    def query_outputs(self, task_id: str) -> dict:
        """查询任务状态与结果; 规范化返回 {status, results, ...}"""
        url = f"{COMFRUN_BASE}/outputs"
        headers = {"Authorization": f"Bearer {self.api_key}",
                   "Content-Type": "application/json"}
        payload = {"apiKey": self.api_key, "taskId": task_id}
        resp = requests.post(url, json=payload, headers=headers, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            code = data.get("code")
            msg = data.get("msg", "查询失败")
            # 813=任务已排队, 804=任务运行中 → 视为仍在进行，继续轮询
            if code in (813, 804):
                return {"status": "RUNNING", "code": code, "msg": msg,
                        "results": []}
            return {"status": "FAILED", "error": msg, "code": code}
        inner = data.get("data")
        # 情况1: data 为文件列表 [{fileUrl,...}] → 有 fileUrl 即成功
        if isinstance(inner, list):
            files = [f.get("fileUrl") for f in inner if isinstance(f, dict) and f.get("fileUrl")]
            if files:
                return {"status": "SUCCESS", "results": files, "code": 0, "file_urls": files}
            return {"status": "RUNNING", "results": [], "code": 0}
        # 情况2: data 为 dict (可能含 status / results)
        if isinstance(inner, dict):
            status = inner.get("status", inner.get("taskStatus", "RUNNING"))
            return {"status": status, "results": inner.get("results", []),
                    "code": 0, **inner}
        # 情况3: 无 data
        return {"status": "RUNNING", "results": [], "code": 0}

    def poll_task(self, task_id: str, poll_interval=5.0, max_wait=3600.0,
                  progress_callback=None):
        """轮询任务直到完成, 返回最终结果 dict (data)"""
        import time
        waited = 0.0
        last_status = ""
        while waited < max_wait:
            result = self.query_outputs(task_id)
            status = result.get("status", "RUNNING")
            if status != last_status:
                last_status = status
                if progress_callback:
                    progress_callback(status)
            # status 取值示例: QUEUED/RUNNING/SUCCESS/FAILED
            if status in ("SUCCESS", "FAILED"):
                return result
            time.sleep(poll_interval)
            waited += poll_interval
            if progress_callback:
                progress_callback(f"RUNNING ({int(waited)}s)")
        raise TimeoutError(f"任务 {task_id} 超时 (>{max_wait}s)")

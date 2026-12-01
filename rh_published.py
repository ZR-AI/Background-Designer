"""调用 RunningHub 上「已发布工作流」（workflowId + nodeInfoList）。"""
from io import BytesIO
import os
import sys
import time

from PIL import Image
import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import rh_h3
from runninghub_client import ComfyWorkflowClient

BASE = "https://www.runninghub.cn/task/openapi"


def app_nodes(app_id):
    def _fetch(key):
        try:
            response = requests.get(
                "https://www.runninghub.cn/api/webapp/apiCallDemo",
                params={"apiKey": key, "webappId": app_id}, timeout=30,
            )
            response.raise_for_status()
            result = response.json()
        except requests.HTTPError as error:
            if rh_h3.is_key_unavailable_error(error):
                raise
            raise RuntimeError(f"无法读取 RunningHub 应用 {app_id} 的节点信息") from None
        except (requests.RequestException, ValueError):
            # 请求地址含 API Key，不拼入任务错误。
            raise RuntimeError(f"无法读取 RunningHub 应用 {app_id} 的节点信息") from None
        nodes = (result.get("data") or {}).get("nodeInfoList")
        if result.get("code") != 0 or not nodes:
            message = result.get("msg") or "未返回可配置节点"
            raise RuntimeError(f"RunningHub 应用 {app_id} 节点读取失败：{message}")
        return nodes

    return rh_h3.with_failover(_fetch)


def _submit_app(app_id, node_values, key):
    payload = {
        "apiKey": key, "webappId": int(app_id),
        "nodeInfoList": [
            {"nodeId": node, "fieldName": field, "fieldValue": str(value)}
            for node, field, value in node_values
        ],
    }
    response = requests.post(
        f"{BASE}/ai-app/run", headers={"Authorization": f"Bearer {key}"},
        json=payload, timeout=60,
    )
    response.raise_for_status()
    result = response.json()
    task_id = (result.get("data") or {}).get("taskId")
    if task_id:
        return task_id
    message = result.get("msg") or "未返回任务 ID"
    raise RuntimeError(f"RunningHub 应用 {app_id} 提交失败：{message}")


def run_app(app_id, node_values, out_path, timeout=900, *, queue_wait=None, api_key=None):
    """调用指定 AI 应用，并保存第一张输出图片。支持多 Key 自动切换。"""
    wait = rh_h3.QUEUE_MAX_WAIT if queue_wait is None else queue_wait
    if api_key is not None:
        key = api_key
        deadline = time.monotonic() + max(0, wait)
        while True:
            try:
                task_id = _submit_app(app_id, node_values, key)
                break
            except RuntimeError as error:
                if "TASK_QUEUE_MAXED" not in str(error) or time.monotonic() >= deadline:
                    raise
                time.sleep(10)
    else:
        def _submit(candidate):
            return candidate, _submit_app(app_id, node_values, candidate)

        key, task_id = rh_h3.with_failover(_submit, queue_wait=wait)

    outcome = ComfyWorkflowClient(key).poll_task(task_id, max_wait=timeout)
    if outcome["status"] != "SUCCESS":
        raise RuntimeError(f"RunningHub 应用 {app_id} 生成失败：{outcome.get('error') or task_id}")
    for item in outcome.get("results") or outcome.get("file_urls") or []:
        url = (item.get("fileUrl") or item.get("url")) if isinstance(item, dict) else item
        if not url:
            continue
        image_response = requests.get(url, timeout=180)
        image_response.raise_for_status()
        with Image.open(BytesIO(image_response.content)) as image:
            size = image.size
            temporary = f"{out_path}.part"
            image.save(temporary, format="PNG")
        os.replace(temporary, out_path)
        return size
    raise RuntimeError(f"RunningHub 应用 {app_id} 未返回图片")

def run_published(workflow_id, node_values, api_key=None, timeout=600, verbose=True):
    """workflow_id: 平台工作流 ID（数字）；node_values: {"节点ID:字段名": 值} 或 [(nodeId,fieldName,fieldValue)]"""
    if isinstance(node_values, dict):
        items = []
        for k, v in node_values.items():
            node_id, field = k.split(":", 1)
            items.append({"nodeId": node_id, "fieldName": field, "fieldValue": v})
    else:
        items = [{"nodeId": n, "fieldName": f, "fieldValue": v} for n, f, v in node_values]

    def _create(candidate):
        payload = {"apiKey": candidate, "workflowId": str(workflow_id), "nodeInfoList": items}
        r = requests.post(f"{BASE}/create", json=payload, timeout=60)
        r.raise_for_status()
        data = r.json()
        if data.get("code") != 0:
            raise RuntimeError(f"提交失败: {data.get('msg')} | {str(data)[:200]}")
        return candidate, data["data"]["taskId"]

    if api_key:
        key, tid = _create(api_key)
    else:
        key, tid = rh_h3.with_failover(_create, queue_wait=rh_h3.QUEUE_MAX_WAIT)
    if verbose:
        print("taskId", tid, flush=True)
    deadline = time.time() + timeout
    while time.time() < deadline:
        s = requests.post(f"{BASE}/status", json={"apiKey": key, "taskId": tid}, timeout=30).json()
        st = (s.get("data") or "").upper() if isinstance(s.get("data"), str) else str(s.get("data"))
        if st in ("SUCCESS", "FAILED"):
            out = requests.post(f"{BASE}/outputs", json={"apiKey": key, "taskId": tid}, timeout=30).json()
            return {"taskId": tid, "status": st, "raw": out}
        time.sleep(5)
    return {"taskId": tid, "status": "TIMEOUT"}

if __name__ == "__main__":
    wf_id = sys.argv[1]
    print(run_published(wf_id, {}))

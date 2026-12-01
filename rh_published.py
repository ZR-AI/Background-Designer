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
    try:
        response = requests.get(
            "https://www.runninghub.cn/api/webapp/apiCallDemo",
            params={"apiKey": rh_h3.API_KEY, "webappId": app_id}, timeout=30,
        )
        response.raise_for_status()
        result = response.json()
    except (requests.RequestException, ValueError):
        # 请求地址含 API Key，不拼入任务错误。
        raise RuntimeError(f"无法读取 RunningHub 应用 {app_id} 的节点信息") from None
    nodes = (result.get("data") or {}).get("nodeInfoList")
    if result.get("code") != 0 or not nodes:
        raise RuntimeError(f"RunningHub 应用 {app_id} 未返回可配置节点")
    return nodes


def run_app(app_id, node_values, out_path, timeout=900, *, queue_wait=None):
    """调用指定 AI 应用，并保存第一张输出图片。"""
    key = rh_h3.API_KEY
    payload = {
        "apiKey": key, "webappId": int(app_id),
        "nodeInfoList": [
            {"nodeId": node, "fieldName": field, "fieldValue": str(value)}
            for node, field, value in node_values
        ],
    }
    deadline = time.monotonic() + (rh_h3.QUEUE_MAX_WAIT if queue_wait is None else queue_wait)
    while True:
        response = requests.post(
            f"{BASE}/ai-app/run", headers={"Authorization": f"Bearer {key}"},
            json=payload, timeout=60,
        )
        response.raise_for_status()
        result = response.json()
        task_id = (result.get("data") or {}).get("taskId")
        if task_id:
            break
        message = result.get("msg") or "未返回任务 ID"
        if "TASK_QUEUE_MAXED" not in message or time.monotonic() >= deadline:
            raise RuntimeError(f"RunningHub 应用 {app_id} 提交失败：{message}")
        time.sleep(10)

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
    key = api_key or rh_h3.API_KEY
    if isinstance(node_values, dict):
        items = []
        for k, v in node_values.items():
            node_id, field = k.split(":", 1)
            items.append({"nodeId": node_id, "fieldName": field, "fieldValue": v})
    else:
        items = [{"nodeId": n, "fieldName": f, "fieldValue": v} for n, f, v in node_values]
    payload = {"apiKey": key, "workflowId": str(workflow_id), "nodeInfoList": items}
    r = requests.post(f"{BASE}/create", json=payload, timeout=60)
    data = r.json()
    if data.get("code") != 0:
        raise RuntimeError(f"提交失败: {data.get('msg')} | {str(data)[:200]}")
    tid = data["data"]["taskId"]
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

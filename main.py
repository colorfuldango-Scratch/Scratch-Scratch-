import os
import json
import time
import traceback
import threading
import requests
import websocket
from flask import Flask

app = Flask(__name__)

USERNAME = os.environ.get("SCRATCH_USERNAME")
SESSION_ID = os.environ.get("SCRATCH_SESSION_ID")
HOST_PROJECT_ID = "1451410788"

OPCODE_MAP = {
    "event_whenflagclicked": "01",
    "motion_movesteps": "10",
    "motion_turnright": "11",
    "motion_turnleft": "12",
    "motion_gotoxy": "13",
    "control_repeat": "20",
    "control_forever": "21",
}

def get_cloud_var_http(project_id, var_name):
    """Scratch公式ログAPIから最新の値を取得"""
    url = f"https://clouddata.scratch.mit.edu/logs?projectid={project_id}&limit=15&offset=0"
    res = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
    if res.status_code == 200:
        for entry in res.json():
            if entry.get("name") in (f"☁ {var_name}", var_name):
                return str(entry.get("value", "0"))
    return "0"

def set_cloud_vars_ws(project_id, updates):
    """書き込む瞬間だけWebSocketを繋いで送信し即切断する（メモリ・切断対策）"""
    ws = websocket.create_connection(
        "wss://clouddata.scratch.mit.edu/",
        header=[
            f"Cookie: scratchsessionsid={SESSION_ID};",
            "Origin: https://scratch.mit.edu",
            "User-Agent: Mozilla/5.0"
        ],
        timeout=10
    )
    # ハンドシェイク送信
    ws.send(json.dumps({
        "method": "handshake",
        "user": USERNAME,
        "project_id": str(project_id)
    }) + "\n")
    time.sleep(0.2)

    for var_name, val in updates.items():
        ws.send(json.dumps({
            "method": "set",
            "user": USERNAME,
            "project_id": str(project_id),
            "name": f"☁ {var_name}",
            "value": str(val)
        }) + "\n")
        time.sleep(0.25)

    ws.close()

def encode_project(target_project_id):
    """project_tokenを取得してproject.jsonを数値コードに変換"""
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    meta_res = requests.get(f"https://api.scratch.mit.edu/projects/{target_project_id}", headers=headers, timeout=10)
    if meta_res.status_code != 200:
        return "999"

    token = meta_res.json().get("project_token")
    if not token:
        return "999"

    proj_res = requests.get(f"https://projects.scratch.mit.edu/{target_project_id}?token={token}", headers=headers, timeout=10)
    if proj_res.status_code != 200:
        return "999"

    data = proj_res.json()
    encoded_list = []

    for target in data.get("targets", []):
        if target.get("isStage"):
            continue
        for block in target.get("blocks", {}).values():
            if not isinstance(block, dict):
                continue
            opcode = block.get("opcode")
            if opcode in OPCODE_MAP:
                code = OPCODE_MAP[opcode]
                inputs = block.get("inputs", {})
                val = "000"
                for key in ["STEPS", "DEGREES", "TIMES"]:
                    if key in inputs:
                        try:
                            raw_val = int(float(inputs[key][1][1]))
                            val = f"{abs(raw_val):03d}"
                        except Exception:
                            val = "010"
                encoded_list.append(code + val)

    result = "".join(encoded_list)
    return result[:250] if result else "998"

def scratch_worker():
    last_heartbeat = 0
    print("超軽量モードでクラウド変数の監視を開始しました！", flush=True)

    while True:
        try:
            req_val = get_cloud_var_http(HOST_PROJECT_ID, "REQUEST_ID")

            if time.time() - last_heartbeat > 20:
                print(f"[稼働中] REQUEST_ID = {req_val}", flush=True)
                last_heartbeat = time.time()

            if req_val and req_val not in ("0", "None", ""):
                print(f"リクエスト受信: {req_val}", flush=True)
                encoded_data = encode_project(req_val)
                print(f"送信データ: {encoded_data}", flush=True)

                set_cloud_vars_ws(HOST_PROJECT_ID, {
                    "PROGRAM_DATA": encoded_data,
                    "REQUEST_ID": "0"
                })
                print("Scratchへの送信完了！", flush=True)

            time.sleep(1.5)

        except Exception as e:
            print(f"エラー発生、5秒後に再試行: {e}", flush=True)
            traceback.print_exc()
            time.sleep(5)

@app.route("/")
def health_check():
    return "OK"

if __name__ == "__main__":
    t = threading.Thread(target=scratch_worker, daemon=True)
    t.start()
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

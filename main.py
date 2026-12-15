import os
import time
import traceback
import threading
import requests
import scratchattach as scratch3
from flask import Flask

app = Flask(__name__)

# --- 設定（Renderの環境変数から読み込む） ---
USERNAME = os.environ.get("SCRATCH_USERNAME")
SESSION_ID = os.environ.get("SCRATCH_SESSION_ID")
HOST_PROJECT_ID = "1451410788"  # ①のプロジェクトID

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
    """Scratch公式のクラウドログAPIから最新の変数値を取得する（切断されない）"""
    url = f"https://clouddata.scratch.mit.edu/logs?projectid={project_id}&limit=20&offset=0"
    headers = {"User-Agent": "Mozilla/5.0"}
    res = requests.get(url, headers=headers, timeout=10)
    if res.status_code == 200:
        logs = res.json()
        target_name = f"☁ {var_name}"
        for entry in logs:
            if entry.get("name") == target_name or entry.get("name") == var_name:
                return str(entry.get("value", "0"))
    return "0"

def fetch_project_json(target_project_id, session=None):
    """Scratch APIからproject_tokenを取得してproject.jsonをダウンロードする"""
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "application/json"
    }
    meta_url = f"https://api.scratch.mit.edu/projects/{target_project_id}"
    meta_res = requests.get(meta_url, headers=headers, timeout=10)
    
    if meta_res.status_code == 200:
        token = meta_res.json().get("project_token")
        if token:
            proj_url = f"https://projects.scratch.mit.edu/{target_project_id}?token={token}"
            proj_res = requests.get(proj_url, headers=headers, timeout=10)
            if proj_res.status_code == 200:
                return proj_res.json()

    if session is not None:
        try:
            proj = session.connect_project(int(target_project_id))
            return proj.raw_json()
        except Exception as e:
            print(f"session経由の取得も失敗: {e}", flush=True)

    return None

def encode_project(target_project_id, session=None):
    """②のproject.jsonを取得して、クラウド変数で送れる数字の羅列に変換する"""
    data = fetch_project_json(target_project_id, session)
    if not data:
        return "999"

    encoded_list = []

    for target in data.get("targets", []):
        if target.get("isStage"):
            continue
        
        blocks = target.get("blocks", {})
        for block_id, block in blocks.items():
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
    """HTTP監視＋送信時のみWebSocket接続する安定版ループ"""
    session = None
    last_heartbeat = 0

    while True:
        try:
            if session is None:
                print("session_id を使用してScratchにログイン中...", flush=True)
                session = scratch3.login_by_id(SESSION_ID, username=USERNAME)
                print("ログイン完了！クラウド変数の監視を開始します！", flush=True)

            # 公式クラウドログAPIから直接最新の REQUEST_ID を取得
            req_val = get_cloud_var_http(HOST_PROJECT_ID, "REQUEST_ID")

            if time.time() - last_heartbeat > 30:
                print(f"[稼働中] 現在の REQUEST_ID = {req_val}", flush=True)
                last_heartbeat = time.time()

            if req_val and req_val != "0" and req_val != "None":
                print(f"プロジェクトID {req_val} の解析リクエストを受信！", flush=True)
                encoded_data = encode_project(req_val, session)
                print(f"送信データ: {encoded_data}", flush=True)

                # 書き込む瞬間だけ新しくクラウド接続を開く
                conn = session.connect_cloud(HOST_PROJECT_ID)
                time.sleep(0.3)
                conn.set_var("PROGRAM_DATA", encoded_data)
                time.sleep(0.5)
                conn.set_var("REQUEST_ID", "0")
                conn.disconnect()
                print("Scratchへの送信が完了しました！", flush=True)

            time.sleep(1.0)

        except Exception as e:
            print(f"エラー発生、5秒後に再試行します: {e}", flush=True)
            traceback.print_exc()
            session = None
            time.sleep(5)

@app.route("/")
def health_check():
    return "Scratch Emulator Server is Running!"

if __name__ == "__main__":
    t = threading.Thread(target=scratch_worker, daemon=True)
    t.start()
    
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

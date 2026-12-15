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

# ブロックを独自の数値コードに変換する辞書
OPCODE_MAP = {
    "event_whenflagclicked": "01",
    "motion_movesteps": "10",
    "motion_turnright": "11",
    "motion_turnleft": "12",
    "motion_gotoxy": "13",
    "control_repeat": "20",
    "control_forever": "21",
}

def encode_project(target_project_id):
    """②のproject.jsonを取得して、クラウド変数で送れる数字の羅列に変換する"""
    url = f"https://projects.scratch.mit.edu/{target_project_id}"
    res = requests.get(url)
    if res.status_code != 200:
        return "999"

    data = res.json()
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
    """Scratchのクラウド変数を監視するループ"""
    while True:
        try:
            print("session_id を使用してScratchに接続中...", flush=True)
            session = scratch3.login_by_id(SESSION_ID, username=USERNAME)
            conn = session.connect_cloud(HOST_PROJECT_ID)
            events = scratch3.CloudEvents(HOST_PROJECT_ID)

            @events.event
            def on_set(event):
                if event.var == "REQUEST_ID" and str(event.value) != "0":
                    target_id = str(event.value)
                    print(f"プロジェクトID {target_id} の解析リクエストを受信！", flush=True)
                    
                    encoded_data = encode_project(target_id)
                    print(f"送信データ: {encoded_data}", flush=True)
                    
                    conn.set_var("PROGRAM_DATA", encoded_data)
                    time.sleep(0.2)
                    conn.set_var("REQUEST_ID", "0")

            print("クラウド変数の監視を開始しました！", flush=True)
            events.start(thread=False)

        except Exception as e:
            print(f"エラー発生、10秒後に再接続します: {e}", flush=True)
            traceback.print_exc()
            time.sleep(10)

@app.route("/")
def health_check():
    return "Scratch Emulator Server is Running!"

if __name__ == "__main__":
    t = threading.Thread(target=scratch_worker, daemon=True)
    t.start()
    
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)

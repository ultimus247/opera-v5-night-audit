import ctypes, time, re, subprocess, os, io, inspect
from PIL import Image
from openadapt_evals import ApiAgent
from openadapt_evals.adapters import LocalAdapter
from openadapt_evals.adapters.base import BenchmarkTask, BenchmarkObservation

SEND_W, SEND_H = 1280, 800

# ============================================================
# Claude model
# ============================================================
# The model every vision call in this repo uses. Change it HERE to move all the
# labs at once: the nightly OPERA Auto-Update task runs `git pull`, so the next
# update picks it up on every machine. config.py is deliberately not involved -
# the model is not machine-specific, and a per-machine copy is how a lab gets
# left behind on a retired model.
#
# Set OPERA_CLAUDE_MODEL in the environment to try another model for one run
# without editing or committing anything.
CLAUDE_MODEL = os.environ.get("OPERA_CLAUDE_MODEL") or "claude-sonnet-5-5"

# Current Claude models think before they answer, and thinking tokens are spent
# out of max_tokens. Every cap in this repo was sized for a model that did not
# think, so they are set high now: too low and the budget is gone before any
# text is produced, leaving an empty answer instead of a date.
VISION_MAX_TOKENS = 4000
OCR_MAX_TOKENS = 2000


def response_text(resp):
    """The text of a Messages response, skipping thinking and other blocks.

    resp.content[0] is not the answer on a model that thinks - it is usually a
    thinking block, which has no .text and used to raise AttributeError here.
    """
    blocks = getattr(resp, "content", [])
    parts = [
        getattr(b, "text", "")
        for b in blocks
        if getattr(b, "type", "") == "text"
    ]
    return "\n".join(p for p in parts if p).strip()


# openadapt_evals' ApiAgent falls back to the model its own release pinned
# (0.98.0 pins the retired claude-sonnet-4-5-20250929), so CLAUDE_MODEL is
# passed in rather than inherited. update.bat refreshes this repo but never the
# pip packages, so each lab runs whatever openadapt_evals was installed on it;
# only pass arguments the installed version actually declares.
_AGENT_PARAMS = inspect.signature(ApiAgent.__init__).parameters


def _api_agent():
    """An ApiAgent pinned to CLAUDE_MODEL."""
    kwargs = {"provider": "anthropic"}
    if "model" in _AGENT_PARAMS:
        kwargs["model"] = CLAUDE_MODEL
    else:
        log("  WARNING: installed openadapt_evals takes no model argument; "
            "it will use its own default, which may be a retired model. "
            "Upgrade with: pip install -U openadapt_evals")
    if "max_tokens" in _AGENT_PARAMS:
        kwargs["max_tokens"] = VISION_MAX_TOKENS
    return ApiAgent(**kwargs)

def log(msg):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"{ts} {msg}")

def click_raw(x, y):
    ctypes.windll.user32.SetCursorPos(x, y)
    time.sleep(0.3)
    ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.1)
    ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
    log(f"  Clicked ({x},{y})")

def press_key(key_name):
    keys = {"enter": 0x0D, "tab": 0x09, "escape": 0x1B, "space": 0x20}
    vk = keys.get(key_name.lower(), 0)
    if vk:
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        log(f"  Pressed {key_name}")

def type_text(text):
    for ch in text:
        vk = ctypes.windll.user32.VkKeyScanW(ord(ch))
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
    log(f"  Typed: {text}")

def do(instruction, wait=3):
    log(f"  Task: {instruction}")
    agent = _api_agent()
    adapter = LocalAdapter()
    task = BenchmarkTask(task_id="auto", instruction=instruction, domain="opera")
    obs = adapter.observe()
    orig_w, orig_h = obs.viewport
    img = Image.open(io.BytesIO(obs.screenshot))
    resized = img.resize((SEND_W, SEND_H))
    buf = io.BytesIO()
    resized.save(buf, format="PNG")
    new_obs = BenchmarkObservation(screenshot=buf.getvalue(), viewport=(SEND_W, SEND_H))
    action = agent.act(new_obs, task)
    raw = (action.raw_action or {}).get("code", "")
    log(f"  Claude: {raw} type={action.type}")
    sx, sy = orig_w / SEND_W, orig_h / SEND_H
    m = re.search(r"click\((\d+),\s*(\d+)\)", raw)
    if m:
        x = int(int(m.group(1)) * sx)
        y = int(int(m.group(2)) * sy)
        click_raw(x, y)
    km = re.search(r"press\('(\w+)'\)", raw)
    if km:
        press_key(km.group(1))
    tm = re.search(r"type\('([^']+)'\)", raw)
    if tm:
        type_text(tm.group(1))
    time.sleep(wait)
    return action.type, raw

def check(question, wait=3):
    result, _ = do(question + " If no action is needed, reply DONE.", wait=wait)
    return result == "done"

def open_opera():
    log("Opening IE with OPERA...")
    subprocess.Popen([r"C:\Program Files\Internet Explorer\iexplore.exe"])
    time.sleep(15)

def login():
    log("Logging into OPERA...")
    do("Click the Login button on the OPERA login screen. Username and password are already filled in.")
    time.sleep(5)

def navigate(button_name):
    log(f"Navigating to {button_name}...")
    do(f"Click the {button_name} button on the OPERA main menu.")
    time.sleep(5)

def wait_and_handle(prompt, max_checks=30, interval=30, auto_logoff=True):
    """Monitor until End of Day completes.

    Returns True when we detect the OPERA main menu (routine complete).
    When auto_logoff=True, also clicks Log off before returning.
    Pass auto_logoff=False to let the caller handle logoff (e.g. to read
    the business date first).
    """
    for i in range(max_checks):
        log(f"  Monitor check {i+1}/{max_checks}")
        is_done = check(prompt, wait=0)
        if is_done:
            at_menu = check("Are you on the OPERA main menu showing PMS, End of Day, SFA buttons, with a [Log off] link in the upper left of the window under Welcome Opera Supervisor? If yes no action needed.")
            if at_menu:
                if auto_logoff:
                    log("  Back at main menu - clicking Log off")
                    do("Click the [Log off] link in the upper left of the OPERA main menu, located under Welcome Opera Supervisor.")
                    time.sleep(3)
                else:
                    log("  Back at main menu - caller will handle logoff")
                return True
            log("  No action needed, waiting...")
        time.sleep(interval)
        if i > 10:
            # Check if Print Final Reports with all Filed - click Close
            check("If you see Print Final Reports with ALL reports showing Filed status, click the Close button. Otherwise no action needed.", wait=5)
            time.sleep(10)
            result, _ = do("Look at the End of Day Routine screen. Do ALL 6 steps have X marks? If yes, click the EXIT button at the BOTTOM of the End of Day Routine window - it is next to Start and Setup buttons. Do NOT click End of Day on the main menu. If not all steps complete, reply DONE.")
            if result != "done":
                log("  End of Day complete, exiting")
                return True
    return False

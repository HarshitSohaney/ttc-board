# Plan: Custom Message Display via HTTP Server on Pico

## Context
The TTC dashboard has a ~10px vertical gap (between the route label at y=28 and the prediction rows at y=40) that the user wants to use for custom messages. The message should be updatable remotely without changing code on the Pi. We'll run `adafruit_httpserver` on the Pico itself, accepting POST requests with a passcode + message from the local network.

## Prerequisite
Copy the `adafruit_httpserver` library folder to `/lib/` on the CIRCUITPY drive (from the Adafruit CircuitPython bundle matching CircuitPython 10.x).

## Files to Modify

### 1. `settings.toml` — Add hashed passcode
Store a SHA-256 hex digest of your passcode (not the plaintext):
```toml
MESSAGE_PASSCODE_HASH = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
```
Generate it with: `python3 -c "import hashlib; print(hashlib.sha256(b'your_secret_here').hexdigest())"`

### 2. `dashboard.py` — Message label + scrolling

**In `__init__`** (after the route_label block, before direction labels):
- Add `self.message_label` at y=34 (centered in the gap), yellow color (`0xFFFF00`)
- Add scroll state: `self.message_text`, `self.message_scroll_x`, `self.message_needs_scroll`

**New method `update_message(text)`:**
- Sets label text
- If text pixel width > 64px (~10 chars): enable marquee scrolling, start x=64 (off-screen right)
- If short enough: center it statically
- Empty string `""` clears the message

**In `tick()`** — add scroll animation:
- If scrolling enabled: decrement `message_label.x` by 1 each tick (150ms)
- When fully scrolled off left edge, reset to x=64
- Speed: ~6-7 px/sec, a 20-char message takes ~27s per pass

### 3. `code.py` — HTTP server setup

**New import:**
```python
from adafruit_httpserver import Server, Request, JSONResponse, POST
```

**After `pool` creation (line 54):**
```python
server = Server(pool, debug=True)
```

**After WiFi credential retrieval:**
```python
import hashlib
message_passcode_hash = getenv("MESSAGE_PASSCODE_HASH")
```

**After `dashboard.fade_in()`, before main loop — define route + start server:**
```python
@server.route("/message", [POST])
def handle_message(request: Request):
    body = request.json()
    passcode = body.get("passcode", "")
    incoming_hash = hashlib.sha256(passcode.encode()).hexdigest()
    if incoming_hash != message_passcode_hash:
        return JSONResponse(request, {"error": "Unauthorized"}, status=(401, "Unauthorized"))
    text = body.get("message", "")
    dashboard.update_message(text)
    return JSONResponse(request, {"status": "ok", "message": text})

server.start(str(wifi.radio.ipv4_address))
print("Server started at", wifi.radio.ipv4_address)
```

**In main loop — add non-blocking poll:**
```python
try:
    server.poll()
except OSError as e:
    print("Server error:", e)
```

## Usage
```bash
# Set a message
curl -X POST http://<PICO_IP>:5000/message \
  -H "Content-Type: application/json" \
  -d '{"passcode": "your_secret_here", "message": "Hello!"}'

# Clear the message
curl -X POST http://<PICO_IP>:5000/message \
  -H "Content-Type: application/json" \
  -d '{"passcode": "your_secret_here", "message": ""}'
```

The Pico's IP is printed to serial console on startup.

## Verification
1. Flash the updated code, connect via serial console, confirm IP + "Server started" printed
2. Send a short message via curl — confirm it appears centered at y=34 in yellow
3. Send a long message (>10 chars) — confirm it scrolls marquee-style
4. Send wrong passcode — confirm 401 response, no display change
5. Send empty message — confirm the message area clears

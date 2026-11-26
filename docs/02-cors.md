# Chunk 2 — CORS and connectivity

**Code delivered:** explicit configurable origins, browser preflight support for JSON
requests, and tests for accepted/rejected origins and error responses.

## Configure the browser origin

In `.env`, set the origins of the pages hosting your Unity WebGL build:

```dotenv
CORS_ORIGINS=["http://localhost:8080","http://192.168.1.50:8080"]
```

Use your real LAN IP if applicable. Restart the API after configuration changes. An origin
contains scheme, hostname, and port, with no path or trailing slash. `localhost` and
`127.0.0.1` are different origins. The API's own URL is not the origin of the Unity page.

The middleware permits GET and POST and the Content-Type/Authorization request headers.
It handles OPTIONS preflight requests automatically. Credentials/cookies are disabled;
no wildcard origin is used.

The example Authorization header allowance supports future token-based integration;
it does not itself add authentication to the API.

Reference: [FastAPI CORS](https://fastapi.tiangolo.com/tutorial/cors/).

## Make the API reachable

| Unity runtime | API base URL |
| --- | --- |
| Editor or PC player on this computer | `http://127.0.0.1:8000` |
| Quest/Android device on the same Wi-Fi | `http://YOUR_PC_LAN_IP:8000` |
| Android emulator on this computer | Usually `http://10.0.2.2:8000` |
| WebGL | Reachable API URL, with the build page's origin allowed above |

For another device, bind the API to the network interface:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

`0.0.0.0` is a listen address, not a URL to enter in Unity. If Windows prompts, allow
access on your trusted private network. Native Unity networking is not subject to browser
CORS enforcement; it still needs routing, a reachable server, and platform permissions.

An HTTPS WebGL page should call an HTTPS API to avoid mixed-content blocking. Browser
microphone access also requires HTTPS or localhost. Serving a WebGL build from an
insecure LAN HTTP page may allow text requests but will not provide browser microphone
access. CORS configuration does not fix either restriction.

## Check a preflight

```powershell
Invoke-WebRequest -Method Options `
  -Uri http://127.0.0.1:8000/api/interviews/start `
  -Headers @{
    Origin = "http://localhost:8080"
    "Access-Control-Request-Method" = "POST"
    "Access-Control-Request-Headers" = "content-type"
  }
```

Expect status 200 with `Access-Control-Allow-Origin: http://localhost:8080` when that
origin is configured. A disallowed preflight returns 400.

Proceed to [chunk 3](03-unity.md).

# Linking the two laptops

```
Raul (gateway :8000) ──ssh -L 8001──▶ Radu (heavy node, 127.0.0.1:8001 only)
        AI_SERVER_URL=http://127.0.0.1:8001       LM Studio :1234, Wan 2.1 VACE
```

The gateway reaches Radu's server through an **SSH tunnel**, so:
- `AI_SERVER_URL` stays `http://127.0.0.1:8001`;
- port 8001 is never opened to the network;
- the traffic is encrypted;
- the same SSH session starts the server and streams its log to Raul's terminal.

## 1. Network: both laptops must reach each other on TCP 22

- **Same Wi-Fi/LAN:** works if the network doesn't isolate clients (hackathon and campus Wi-Fi often do).
- **Anywhere (recommended): Tailscale.** On both laptops run `winget install Tailscale.Tailscale`, then log in to **the same
  tailnet**, or have one invite the other's device. Each laptop gets a `100.x.y.z` address that works across networks.

## 2. Radu, once (Administrator PowerShell, in the Seamly folder)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\heavy_node_setup.ps1 -GatewayPublicKey "<Raul's key line>"
```

Raul's key is one line from his `C:\Users\<raul>\.ssh\id_ed25519.pub` (`ssh-ed25519 AAAA… seamly-gateway`).
The script:
- installs and starts the Windows OpenSSH server;
- authorizes the key (in `administrators_authorized_keys`, which is where Windows looks for admin accounts);
- prints the **user**, **repo path** and **IPs** to send to Raul.

The heavy node also needs:
- its `.venv` with `requirements_heavy_16gb.txt` installed;
- LM Studio with `qwen/qwen3-vl-8b`;
- the Wan weights (`docs/STATUS.md` in his repo).

## 3. Raul, each session

```powershell
ssh <user>@<ip> "echo ok"   # first time only: accept the host key, check the login works
.\scripts\connect_heavy_node.ps1 -HostName <ip> -User <user> -RepoPath "<repo path>"            # real Wan
.\scripts\connect_heavy_node.ps1 -HostName <ip> -User <user> -RepoPath "<repo path>" -Driver preview
```

- Keep that terminal open: it carries the tunnel and Radu's log. Ctrl+C stops both.
- If Radu runs the server himself, use `-NoStart` (tunnel only). He must start it with `--host 127.0.0.1 --port 8001`.
- Check from a second terminal with `Invoke-RestMethod http://127.0.0.1:8001/health`. It should show `lm_studio_online: true`
  and `active_vace_driver: diffusers`.
- Stop any local preview heavy node first, because it also uses port 8001. The script refuses to start if the port is taken.

## 4. First real test, in this order

1. **`/health`** through the tunnel, as above.
2. **Plan:** upload a short clip to a project that came from an accepted proposal, poll the job, then read
   `GET /projects/{id}` → `versions[0].analysis.plan`. `compliance.brand_safety_score > 0` means Qwen-VL really ran;
   `0` + "NOT checked" means the fallback plan was used.
3. **Tier 1** edit (no heavy node needed except QA).
4. **Tier 2** edit on a short span (≤ 5 s) first. Watch Radu's log, then check `GET /jobs/{id}` →
   `driver_used` (must not say `preview_compositor`) and `qa`.
5. Then a 15 s span (one 241-frame chunk). Measure the time; Q3 in `docs/PIPELINE.md` assumes about 9 min.

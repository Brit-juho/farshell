# fsh help tunnel — Manage tunnels

Manage the entrance for access from outside (a Cloudflare or ngrok tunnel). `fsh start` normally brings it up for you.
Use these commands to check status, handle exceptions, and publish other local apps. For access scope and auth, see `fsh help access`.

```bash
fsh tunnel list                      # every open tunnel (main + extra ports)
fsh tunnel status                    # tunnel provider, mode (anonymous/named) and run state
fsh tunnel restart                   # force a new tunnel even in a zombie-reconnect state (no response)
fsh tunnel watchdog                  # check/start the daemon that restarts a disconnected tunnel
                                     #   (starts automatically with fsh start; auto-restarts on detection)
fsh tunnel hook                      # check the URL-change hook and run it now (fsh help tunnel-hook)
```

## Fixed domain (named tunnel)

An anonymous tunnel gets a new address whenever the tunnel process is recreated. To keep the address fixed, you need a named tunnel
(a Cloudflare account + a domain you own). An ngrok reserved domain (`VT_TUNNEL_PROVIDER=ngrok` + `VT_NGROK_DOMAIN`) works too.

```bash
fsh tunnel setup                     # named tunnel wizard
fsh tunnel switch <anon|named>       # switch anonymous <-> named
fsh tunnel teardown                  # remove the named tunnel
```

`fsh restart` leaves the tunnel alone, so restarting just the server keeps the address. To keep the address,
always use `fsh restart` instead of `fsh stop && fsh start`.

## Publish another local app

Publish **another local server** (for example port 3000), not FarShell, through a separate tunnel. This works only when the access scope is `all`.

```bash
fsh tunnel expose 3000 "App name" [--mode public|session|pin] [--ttl 1h|24h|7d|30d] [--force] [--auto-renew|--no-auto-renew]
fsh tunnel unexpose 3000             # close that port's tunnel and sharing policy
fsh tunnel pin 3000                  # reissue the access code (tunnel and URL stay)
fsh tunnel mode 3000 <public|session|pin>   # change the share mode (tunnel and URL stay)
fsh tunnel auto 3000 <on|off>        # turn auto re-expose on or off (credentials stay)
```

| Mode | Meaning |
|---|---|
| `session` (default) | Only signed-in devices |
| `pin` | Only people who know the access code |
| `public` | Anyone with the URL (no auth) |

`expose` asks for confirmation because it opens something to the public internet. Remote-control ports such as Chrome remote debugging (9222) open only with `--force`. In the web Ports panel, when the server reports a dangerous port a confirmation window explains why, and the Expose button turns on only after you **type the port number exactly** (focus starts on Cancel; Esc cancels).
Opening a `session` share's public address in a tab goes through the FarShell sign-in check (the app opens straight away if you are signed in), so anyone holding the address learns the terminal's sign-in address. It opens in a new tab rather than in the in-app preview. An exposure whose time has run out is taken down, tunnel included, within a minute.

### Auto re-expose

Without an option, `expose` asks "Re-open this port automatically when it expires or after a reboot?" (default no). Off a terminal (scripts, autostart) it doesn't ask and leaves it off. The web Ports panel's expose dialog has the same choice, and you can change it later from the open tunnel's row menu ("Turn on/off auto re-expose").

When it's on, the exposure is extended by its `--ttl` at expiry instead of being taken down (the access code and signed-in devices keep working). If the tunnel goes away (reboot, `fsh stop`, cloudflared exiting), the server re-opens it within a minute. A quick tunnel **comes back with a new address**, so pick it up with the URL-change hook. Nothing is re-opened when the access scope isn't `all`. To end it, run `fsh tunnel unexpose`.

## Get notified when the address changes

For a hook that publishes the tunnel URL to Notion, Slack and the like whenever it changes, see `fsh help tunnel-hook`.

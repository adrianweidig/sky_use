# Phone status during Live

Studio can show one phone whether a Live session is ready, busy, paused or waiting for review. The feature starts off. Neither opening Studio nor starting Live opens a network port. No account or relay is involved.

## Pair a phone

1. Start **Live** in Studio. Choose the window, region and permissions on your computer. When the session is running, choose **Phone…** at the bottom of the Live page.
2. Enter this computer’s private IP on a trusted network. Pick a PEM certificate chain for that exact IP and its matching local private key. The certificate must already be trusted by the phone. Keep the key on the computer. Do not ignore a certificate warning, share the key, or expose the port to the internet.
3. For an optional suggestion, enable **Suggest templates for review**. This option is available only in guidance mode with a planner. Without it the phone sees status only.
4. Choose **Start pairing**. Studio opens one temporary HTTPS listener and displays a QR code. Scan it privately with a trusted scanner and choose **Connect this phone** within 90 seconds. Avoid sharing the code, saving it, or scanning it through a third-party service. The address shown below the code identifies the listener and does not contain the invitation.
5. On the computer, choose **Disconnect** to withdraw access immediately while Live continues. **Esc** in the dialog stops Live too. Switching to the compact bar, ending Live or closing Studio also revokes the link. To pair again, open a fresh invitation.

`127.0.0.1` and `::1` are for testing from the same computer. A phone on a private network needs the computer’s actual private IP and a route to it. No interfaces, phones or ports are discovered. If a link is blocked by network isolation, leave it off. Studio does not modify firewall rules, generate a certificate or install a trust root.

## What the phone can do

The phone receives a coarse status and whether a suggestion is available or waiting. It cannot see app or window names, task text, screens, microphone data, notes, results, approvals, or credentials from the computer. The page uses English or German according to the phone’s browser.

With templates enabled, a phone may suggest a **summary** or a **next-step hint**. Only these two identifiers are accepted. Studio holds the wording. On the computer choose **Discard** or **Load draft**, edit the text, and send it in Studio yourself. An existing draft takes priority. A suggestion expires after 30 seconds. A change of task or status clears it. An unchanged, unsent template draft is also cleared on a change or disconnect. A phone has no path to send a task, approve an action, enable input, start an app, select a model or change permissions.

## Transport and lifetime

- Studio binds exactly one numeric RFC 1918 IPv4, IPv6 unique-local or loopback address, on a temporary OS-selected port. Its in-memory TLS preflight checks dates, the key pair and IP subject alternative name. The phone must verify its own trust chain. No wildcard, DNS host, public address or plaintext listener is offered.
- TLS 1.2 or newer protects HTTP/1.1. Requests have a 4 KiB total wire budget and a 48-byte body limit. The listener checks the exact Host and requires the expected Origin and a bearer credential on API posts. The static page uses no third-party content.
- A 256-bit invitation travels in the URL fragment. The page removes the fragment on load and sends the code only in an HTTPS authorization header. One successful pairing consumes it. Five failed attempts end the invitation. The new random device token stays in page memory. The server retains hashes and binds the device to its peer IP. No cookies, persistent browser storage or request logs are used. A scanner, operating system or browser may retain its own scan history outside Studio.
- Closing the page asks Studio to disconnect. If that message is lost or the phone goes offline, access ends after 30 seconds without an authenticated poll. A missing Studio heartbeat expires in six seconds. The absolute limit is ten minutes or the end of the current Live session, whichever comes first.

The feature uses [Segno](https://segno.readthedocs.io/en/latest/) 1.6.6 for offline QR creation, [h11](https://h11.readthedocs.io/) 0.16.0 for HTTP and [Python TLS](https://docs.python.org/3/library/ssl.html). If optional dependencies are missing, Studio refuses to open the listener.

## Provenance and checks

This addresses a limited part of Freefall [#154](https://github.com/walidboulanouar/freefall/issues/154), informed by [PR 666](https://github.com/walidboulanouar/freefall/pull/666), [PR 670](https://github.com/walidboulanouar/freefall/pull/670) and [PR 673](https://github.com/walidboulanouar/freefall/pull/673). The private-address policy, fragment invitation and hashed device key are adapted from `src/freefall/pairing.py` in the PR 670 proposal. Copyright (c) 2026 Freefall contributors, [MIT license](../vendor/freefall/LICENSE). SkyUse uses a separate Studio-owned service. It deliberately omits remote task entry and approvals.

[Transport tests](../test/test_phone_link.py) and [Studio tests](../test/test_studio_phone.py) use a synthetic Live job, a disposable certificate and HTTPS on `127.0.0.1` inside a network-isolated Linux ARM64 container with Xvfb. No personal window, production certificate, physical phone or LAN is used. Physical camera scanning, firewall configuration and the phone’s own trust store still require device-specific validation.

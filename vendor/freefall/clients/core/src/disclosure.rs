//! Which hosted services the brain sends the screen, text or audio to, read
//! from its `session.created` (provider, decider, stt), so the client says it
//! at the start of every run, as the Mac app's disclosure does. A brain can
//! use a company because its key is in the shell it was started from; this
//! line is where the user sees that.
//!
//! Same rule as the app (`Disclosure.recipient`): offline checks, push to
//! talk turned off and speech-to-text on this computer send nothing; a
//! self-hosted server (Ollama, LM Studio, vLLM, Nemotron, OpenAI-compatible)
//! is named when its address is remote or it forwards to Ollama Cloud. A vendor
//! this list does not know is named by its own id rather than left out.

use std::net::IpAddr;

use crate::protocol::SessionCreated;

/// Specs that send nothing anywhere, including the speech models the brain
/// runs itself (audio/local_speech.py).
const OFFLINE: &[&str] = &[
    "local",
    "heuristic",
    "none",
    "fake",
    "off",
    "whisper-local",
    "parakeet",
    "canary",
    "whisper",
];

fn company(vendor: &str) -> Option<&'static str> {
    Some(match vendor {
        "openrouter" | "openrouter-realtime" => "OpenRouter",
        "xai" | "grok" | "xai-realtime" => "xAI",
        "openai" | "openai-responses" | "openai-realtime" | "realtime" | "openai-decisions" | "decisions"
        | "chatgpt" | "codex" => "OpenAI",
        "anthropic" | "claude" => "Anthropic",
        "gemini" | "google" | "gemini-live" | "gemini-computer-use" | "gemini-decision" | "gemini-duplex" => "Google",
        "deepseek" => "DeepSeek",
        "dashscope" | "qwen" | "qwen-omni" | "qwen-realtime" => "Alibaba Cloud",
        "vercel" => "Vercel",
        "groq" => "Groq",
        "jev" | "typesafe" => "TypeSafe",
        _ => return None,
    })
}

/// The company behind a routed model id (`google/gemini-3.1-flash-lite`).
fn model_company(model: &str) -> Option<&'static str> {
    let (prefix, _) = model.split_once('/')?;
    Some(match prefix.to_ascii_lowercase().as_str() {
        "google" => "Google",
        "openai" => "OpenAI",
        "anthropic" => "Anthropic",
        "meta-llama" | "meta" => "Meta",
        "mistralai" | "mistral" => "Mistral",
        "qwen" => "Alibaba Cloud",
        "x-ai" | "xai" => "xAI",
        "deepseek" => "DeepSeek",
        "moonshotai" => "Moonshot AI",
        "z-ai" => "Zhipu AI",
        "amazon" => "Amazon",
        "microsoft" => "Microsoft",
        "cohere" => "Cohere",
        _ => return None,
    })
}

fn self_hosted(vendor: &str) -> Option<&'static str> {
    Some(match vendor {
        "ollama" => "Ollama",
        "lmstudio" => "LM Studio",
        "vllm" => "vLLM",
        "sglang" => "SGLang",
        "whisper-http" => "Whisper HTTP",
        "http" => "HTTP decision",
        "nemotron" => "Nemotron",
        "openai-compatible" => "OpenAI-compatible",
        _ => return None,
    })
}

/// The host of `url`, without scheme, credentials, port or IPv6 brackets.
fn host(url: &str) -> &str {
    let rest = url.split_once("://").map_or(url, |(_, r)| r);
    let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
    let authority = authority.rsplit_once('@').map_or(authority, |(_, a)| a);
    if let Some(v6) = authority.strip_prefix('[') {
        return v6.split(']').next().unwrap_or("");
    }
    authority.split(':').next().unwrap_or("")
}

fn is_loopback(host: &str) -> bool {
    host.eq_ignore_ascii_case("localhost") || host.parse::<IpAddr>().is_ok_and(|ip| ip.is_loopback())
}

/// Validate the entire origin, including any suffix after an IPv6 bracket.
/// A separate brain's metadata may be malformed or include terminal escapes.
fn origin_host(value: &str) -> Option<&str> {
    if value.len() > 256 || !value.is_ascii() {
        return None;
    }
    let authority = value
        .strip_prefix("https://")
        .or_else(|| value.strip_prefix("http://"))?;
    let (name, port) = if let Some(v6) = authority.strip_prefix('[') {
        let (addr, suffix) = v6.split_once(']')?;
        addr.parse::<std::net::Ipv6Addr>().ok()?;
        (
            addr,
            if suffix.is_empty() {
                None
            } else {
                Some(suffix.strip_prefix(':')?)
            },
        )
    } else {
        let (name, port) = authority
            .split_once(':')
            .map_or((authority, None), |(n, p)| (n, Some(p)));
        if !name.split('.').all(|label| {
            !label.is_empty()
                && label.len() <= 63
                && !label.starts_with('-')
                && !label.ends_with('-')
                && label.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-')
        }) {
            return None;
        }
        (name, port)
    };
    if let Some(p) = port
        && (p.starts_with('0') || !p.bytes().all(|b| b.is_ascii_digit()) || p.parse::<u16>().is_err())
    {
        return None;
    }
    Some(name)
}

const UNKNOWN: &str = "address unverified";

/// Never remember permission for a recipient that the next launch cannot identify.
pub(crate) fn identifiable(name: &str) -> bool {
    !name.contains(UNKNOWN) && !matches!(name, "an unknown service" | "a screen service configured on the brain")
}

/// Display model ids only. A server may return a URL, a filesystem path or
/// terminal control characters in place of a model name.
pub fn model_id(spec: &str) -> bool {
    let (vendor, model) = spec.split_once(':').map_or((spec, None), |(v, m)| (v, Some(m)));
    let id = |b: u8| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-');
    let starts = |s: &str| s.as_bytes().first().is_some_and(u8::is_ascii_alphanumeric);
    spec.len() <= 256
        && starts(vendor)
        && vendor.bytes().all(id)
        && model.is_none_or(|m| {
            starts(m) && !m.contains("//") && m.bytes().all(|b| id(b) || matches!(b, b':' | b'+' | b'/'))
        })
}

pub fn planner(spec: Option<&str>) -> &str {
    match spec {
        None => "(not reported)",
        Some(s) if model_id(s) => s,
        Some(_) => "(invalid model id)",
    }
}

/// Who `spec` sends data to; None when it stays on this computer.
/// `base_url`: a self-hosted vendor's address as the brain reads it (None:
/// not known here).
pub fn recipient(spec: &str, base_url: &dyn Fn(&str) -> Option<String>) -> Option<String> {
    recipient_from(spec, base_url, None)
}

fn recipient_from(spec: &str, base_url: &dyn Fn(&str) -> Option<String>, reported: Option<&str>) -> Option<String> {
    let mut spec = spec.trim();
    if spec.is_empty() {
        return None;
    }
    // Structured deciders may wrap provider specs. Avoid recursion on
    // arbitrarily nested metadata from a manually selected endpoint.
    let (vendor, rest) = loop {
        let pair = spec.split_once(':').unwrap_or((spec, ""));
        if !pair.0.trim().eq_ignore_ascii_case("structured") {
            break pair;
        }
        spec = pair.1.trim();
    };
    let vendor = vendor.trim().to_ascii_lowercase();
    let rest = rest.trim();
    if OFFLINE.contains(&vendor.as_str()) {
        return None;
    }
    if (vendor == "jev" || vendor == "typesafe") && rest.to_ascii_lowercase().starts_with("openrouter:") {
        return Some("OpenRouter".into());
    }
    if let Some(label) = self_hosted(&vendor) {
        let server = if let Some(origin) = reported {
            match origin_host(origin) {
                Some(name) if is_loopback(name) => None,
                Some(_) => Some(format!("the {label} server at {origin}")),
                None => Some(format!("the {label} server ({UNKNOWN})")),
            }
        } else {
            // Standalone spec inspection only. A session must always use
            // the brain's disclosure, never a guess from this environment.
            match base_url(&vendor).filter(|u| !u.trim().is_empty()) {
                Some(url) if is_loopback(host(url.trim())) => None,
                Some(url) => Some(format!("the {label} server at {}", host(url.trim()))),
                None if vendor != "openai-compatible" => None,
                None => Some(format!("the {label} server set in the brain's config")),
            }
        };
        // A cloud tag also works through an OpenAI-compatible local daemon.
        // Match safety.egress._ollama_cloud in the Python brain.
        let tag = rest.to_ascii_lowercase();
        return match server {
            Some(s) if tag.ends_with("-cloud") || tag.ends_with(":cloud") => {
                Some(format!("Ollama Cloud (through {s})"))
            }
            None if tag.ends_with("-cloud") || tag.ends_with(":cloud") => Some("Ollama Cloud".into()),
            server => server,
        };
    }
    let Some(company) = company(&vendor) else {
        return Some(if model_id(&vendor) {
            vendor
        } else {
            "an unknown service".into()
        });
    };
    match model_company(rest) {
        Some(routed) if routed != company => Some(format!("{company} ({routed} model)")),
        _ => Some(company.into()),
    }
}

/// The brain itself, when `brain_url` is not on this computer: the screen
/// goes to that machine before any model sees it.
pub fn brain_recipient(brain_url: &str) -> Option<String> {
    let host = host(brain_url.trim());
    (!host.is_empty() && !is_loopback(host)).then(|| format!("the brain at {host}"))
}

/// `FREEFALL_<VENDOR>_BASE_URL` from this environment: what a brain
/// started from the same shell reads first.
pub fn env_base_url(vendor: &str) -> Option<String> {
    // Short lines: the public export renames the prefix, and rustfmt must lay
    // this out the same before and after.
    let upper = vendor.to_ascii_uppercase().replace('-', "_");
    let name = format!("FREEFALL_{upper}_BASE_URL");
    std::env::var(name).ok().filter(|v| !v.is_empty())
}

/// Who receives what: each hosted service with the brain's jobs that send
/// to it, in the order planner, safety check, speech-to-text.
fn recipients_with_jobs(
    created: &SessionCreated,
    base_url: &dyn Fn(&str) -> Option<String>,
) -> Vec<(String, Vec<&'static str>)> {
    // A job the brain did not report (an older brain) may leave the computer:
    // it is named as unknown. Speech-to-text the brain keeps here is not a job.
    let endpoints = created.endpoints.as_ref();
    let stt = if created.voice_local == Some(true) && endpoints.and_then(|e| e.stt.as_deref()).is_none() {
        Some(None)
    } else {
        created.stt.as_deref().map(Some)
    };
    let jobs = [
        (
            "planner",
            created.provider.as_deref().map(Some),
            endpoints.and_then(|e| e.provider.as_deref()),
        ),
        (
            "safety check",
            created.decider.as_deref().map(Some),
            endpoints.and_then(|e| e.decider.as_deref()),
        ),
        ("speech-to-text", stt, endpoints.and_then(|e| e.stt.as_deref())),
    ];
    let mut to: Vec<(String, Vec<&'static str>)> = Vec::new();
    for (job, spec, endpoint) in jobs {
        let name = match spec {
            None => "an unknown service".to_string(),
            // SkyUse's named decider rejects remote endpoints. This says nothing
            // about a different provider or about a future prefixed model name.
            Some(Some(s)) if job == "safety check" && s.trim().eq_ignore_ascii_case("skyuse") => continue,
            Some(spec) => match spec.and_then(|s| recipient_from(s, base_url, Some(endpoint.unwrap_or("")))) {
                Some(name) => name,
                None => continue,
            },
        };
        match to.iter_mut().find(|(n, _)| *n == name) {
            Some((_, js)) => js.push(job),
            None => to.push((name, vec![job])),
        }
    }
    // A manually started brain may use another configuration or shell.
    // Its explicit warning takes precedence over assumed loopback defaults.
    if created.screen_local == Some(false)
        && to
            .iter()
            .all(|(_, jobs)| !jobs.contains(&"planner") && !jobs.contains(&"safety check"))
    {
        to.push((
            "a screen service configured on the brain".into(),
            vec!["screen may leave this computer"],
        ));
    }
    to
}

/// The hosted services the brain sends to, as the consent step names them.
/// Empty when everything stays on this computer.
pub fn recipients(created: &SessionCreated, base_url: &dyn Fn(&str) -> Option<String>) -> Vec<String> {
    recipients_with_jobs(created, base_url)
        .into_iter()
        .map(|(name, _)| name)
        .collect()
}

/// One line for the start of a run: who receives what.
pub fn line(created: &SessionCreated, base_url: &dyn Fn(&str) -> Option<String>) -> String {
    let to = recipients_with_jobs(created, base_url);
    if to.is_empty() {
        return "hosted services: none, the brain's planner, safety check and speech-to-text stay on this computer"
            .into();
    }
    let parts: Vec<String> = to.iter().map(|(n, js)| format!("{n} ({})", js.join(", "))).collect();
    format!(
        "hosted services the brain sends screen, text or audio to: {}",
        parts.join("; ")
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::protocol::SessionEndpoints;

    fn none(_: &str) -> Option<String> {
        None
    }

    fn created(provider: &str, decider: &str, stt: &str, voice_local: bool) -> SessionCreated {
        SessionCreated {
            session: "s".into(),
            brain: "freefall/0.2".into(),
            endpoints: None,
            display_all: None,
            routines: None,
            teach: None,
            provider: Some(provider.into()),
            decider: Some(decider.into()),
            stt: Some(stt.into()),
            voice_local: Some(voice_local),
            screen_local: None,
            marks: None,
            tutorial: None,
            watch_checks_per_minute: None,
            watch_usd_per_hour: None,
            owner_proof: None,
        }
    }

    #[test]
    fn a_key_in_the_shell_shows_up_as_a_named_company() {
        let c = created(
            "anthropic:claude-sonnet-5",
            "openai:gpt-6-luna",
            "openai:gpt-4o-mini-transcribe",
            false,
        );
        assert_eq!(
            line(&c, &none),
            "hosted services the brain sends screen, text or audio to: Anthropic (planner); \
             OpenAI (safety check, speech-to-text)"
        );
    }

    #[test]
    fn recipients_are_the_companies_the_line_names() {
        let c = created(
            "anthropic:claude-sonnet-5",
            "openai:gpt-6-luna",
            "openai:gpt-4o-mini-transcribe",
            false,
        );
        assert_eq!(recipients(&c, &none), ["Anthropic", "OpenAI"]);
        let mut local = created("ollama:qwen2.5vl:7b", "local", "off", false);
        local.endpoints = Some(SessionEndpoints {
            provider: Some("http://127.0.0.1:11434".into()),
            ..Default::default()
        });
        assert!(recipients(&local, &none).is_empty());
    }

    #[test]
    fn an_older_brain_that_does_not_say_is_named_as_unknown() {
        let mut old = created("ollama:qwen2.5vl:7b", "local", "", false);
        old.stt = None;
        old.voice_local = None;
        assert_eq!(
            line(&old, &none),
            "hosted services the brain sends screen, text or audio to: the Ollama server (address unverified) (planner); an unknown service (speech-to-text)"
        );
        old.voice_local = Some(true);
        assert_eq!(recipients(&old, &none), ["the Ollama server (address unverified)"]);
    }

    #[test]
    fn only_the_exact_skyuse_decider_is_local() {
        let c = created("fake:demo", "skyuse", "off", false);
        assert!(line(&c, &none).starts_with("hosted services: none"));
        let c = created("skyuse", "skyuse:unknown", "off", false);
        assert!(line(&c, &none).contains("skyuse (planner, safety check)"));
    }

    #[test]
    fn offline_jobs_and_local_voice_are_not_named() {
        let mut c = created("ollama:qwen2.5vl:7b", "local", "openai:gpt-4o-mini-transcribe", true);
        c.endpoints = Some(SessionEndpoints {
            provider: Some("http://localhost:11434".into()),
            ..Default::default()
        });
        assert_eq!(
            line(&c, &none),
            "hosted services: none, the brain's planner, safety check and speech-to-text stay on this computer"
        );
        let off = created("openrouter:google/gemini-3.1-flash-lite", "local", "off", false);
        assert_eq!(
            line(&off, &none),
            "hosted services the brain sends screen, text or audio to: OpenRouter (Google model) (planner)"
        );
    }

    #[test]
    fn specs_name_their_company_like_the_app() {
        assert_eq!(recipient("xai-realtime:grok-voice-latest", &none).as_deref(), Some("xAI"));
        assert_eq!(
            recipient("openrouter-realtime:openai/gpt-realtime-2.1", &none).as_deref(),
            Some("OpenRouter (OpenAI model)")
        );
        assert_eq!(recipient("qwen-realtime:omni", &none).as_deref(), Some("Alibaba Cloud"));
        for alias in ["gemini-decision:small", "gemini-duplex:live"] {
            assert_eq!(recipient(alias, &none).as_deref(), Some("Google"));
        }
        assert_eq!(recipient("openai:gpt-6-luna", &none).as_deref(), Some("OpenAI"));
        assert_eq!(
            recipient("structured:openrouter:google/gemini-2.5-flash", &none).as_deref(),
            Some("OpenRouter (Google model)")
        );
        assert_eq!(
            recipient("jev:openrouter:typesafe/jev-1.14", &none).as_deref(),
            Some("OpenRouter")
        );
        assert_eq!(recipient("jev", &none).as_deref(), Some("TypeSafe"));
        assert_eq!(recipient("groq:whisper-large-v3", &none).as_deref(), Some("Groq"));
        assert_eq!(recipient("whisper-local", &none), None);
        for local in ["parakeet:v3", "canary:180m-flash", "whisper:small", "off"] {
            assert_eq!(recipient(local, &none), None, "{local}");
        }
        assert_eq!(recipient("someco:model", &none).as_deref(), Some("someco"));
    }

    #[test]
    fn a_local_socket_does_not_make_a_cloud_model_local() {
        let local = |_: &str| Some("http://127.0.0.1:11434".to_owned());
        for spec in [
            "ollama:small:cloud",
            "openai-compatible:example:7B-Cloud",
            "structured:ollama:m-cloud",
        ] {
            assert_eq!(recipient(spec, &local).as_deref(), Some("Ollama Cloud"));
        }
        let remote = |_: &str| Some("https://remote.invalid/path".to_owned());
        assert_eq!(
            recipient("ollama:x-cloud", &remote).as_deref(),
            Some("Ollama Cloud (through the Ollama server at remote.invalid)")
        );
        let mut c = created("ollama:small:7b", "local", "off", false);
        c.endpoints = Some(SessionEndpoints {
            provider: Some("http://[::1]:11434".into()),
            ..Default::default()
        });
        c.screen_local = Some(false);
        assert_eq!(recipients(&c, &local), ["a screen service configured on the brain"]);
        assert!(line(&c, &local).contains("screen may leave"));
        c.screen_local = Some(true);
        assert!(recipients(&c, &local).is_empty());
    }

    #[test]
    fn use_brain_origins_for_each_job_even_when_the_client_disagrees() {
        let mut c = created(
            "ollama:fixture",
            "structured:vllm:fixture",
            "openai-compatible:fixture",
            false,
        );
        c.endpoints = Some(SessionEndpoints {
            provider: Some("https://render.invalid:8080".into()),
            decider: Some("https://[2001:db8::1]:8443".into()),
            stt: Some("https://audio.invalid".into()),
        });
        let local = |_: &str| Some("http://localhost:1143".to_owned());
        let names = recipients(&c, &local);
        assert_eq!(
            names,
            [
                "the Ollama server at https://render.invalid:8080",
                "the vLLM server at https://[2001:db8::1]:8443",
                "the OpenAI-compatible server at https://audio.invalid",
            ]
        );
        for name in names {
            assert!(line(&c, &local).contains(&name));
        }
        c.voice_local = Some(true);
        assert!(line(&c, &local).contains("audio.invalid"));
    }

    #[test]
    fn endpoint_metadata_is_validated_again_before_display() {
        let mut c = created("vllm:model", "local", "off", false);
        for v in [
            "unknown",
            "https://127.0.0.1@host.invalid",
            "http://[::1]junk",
            "https://x.invalid/?secret",
            "http://localhost:1234/x",
            "http://[::1]:99999",
            "http://localhost:0",
            "http://localhost:",
            "http://localhost\u{1b}[3m",
            "https://x.invalid#private",
            "file:///test",
            "http://not a host",
            "",
        ] {
            c.endpoints = Some(SessionEndpoints {
                provider: Some(v.into()),
                ..Default::default()
            });
            let names = recipients(&c, &none);
            assert_eq!(names, ["the vLLM server (address unverified)"]);
            assert!(!identifiable(&names[0]));
        }
        c.endpoints = None;
        assert_eq!(
            recipients(&c, &|_| Some("http://127.0.0.1".into())),
            ["the vLLM server (address unverified)"]
        );
    }

    #[test]
    fn unexpected_identifiers_cannot_inject_terminal_output() {
        for spec in [
            "",
            "http://secret.invalid",
            "vendor:foo\nbar",
            "vendor:foo?secret=1",
            "/tmp/file",
        ] {
            assert!(!model_id(spec));
            assert_eq!(planner(Some(spec)), "(invalid model id)");
        }
        assert_eq!(
            recipient("line\nspoof:model", &none).as_deref(),
            Some("an unknown service")
        );
        for spec in ["fake:demo", "ollama:sample-vision:7b", "vllm:example/model_1.2"] {
            assert_eq!(planner(Some(spec)), spec);
        }
    }

    #[test]
    fn self_hosted_servers_are_named_only_off_this_computer() {
        let lan = |_: &str| Some("http://gpu-box.lan:8000/v1".to_string());
        let lo = |_: &str| Some("http://127.0.0.1:11434".to_string());
        let v6 = |_: &str| Some("http://[::1]:8000/v1".to_string());
        assert_eq!(recipient("nemotron", &none), None);
        assert_eq!(recipient("ollama:qwen2.5vl:7b", &lo), None);
        assert_eq!(recipient("vllm:x", &v6), None);
        assert_eq!(
            recipient("nemotron", &lan).as_deref(),
            Some("the Nemotron server at gpu-box.lan")
        );
        assert_eq!(
            recipient("openai-compatible:x", &none).as_deref(),
            Some("the OpenAI-compatible server set in the brain's config")
        );
    }

    #[test]
    fn a_brain_on_another_machine_is_a_recipient() {
        assert_eq!(
            brain_recipient("ws://gpu-box.lan:8765/v1/session").as_deref(),
            Some("the brain at gpu-box.lan")
        );
        assert_eq!(brain_recipient("ws://127.0.0.1:8765/v1/session"), None);
        assert_eq!(brain_recipient("ws://[::1]:8765/v1/session"), None);
        assert_eq!(brain_recipient("ws://localhost:8765/v1/session"), None);
    }
}

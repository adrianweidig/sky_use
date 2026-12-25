//! A protocol fixture for the Linux client. Both peers use a separate daemon
//! by explicit address, never the user's bus, compositor or desktop portal.
use std::io::{BufRead, BufReader};
use std::process::{Child, Command, Stdio};

use super::*;
use zbus::{MatchRule, MessageStream, connection::Builder};

const WAIT: Duration = Duration::from_secs(3);
const REQUEST: &str = "org.freedesktop.portal.Request";
const SESSION: &str = "/org/freedesktop/portal/desktop/session/test/one";

#[test]
fn portal_memory_needs_explicit_consent_version_and_a_stable_scope() {
    let full = restore::Key::new(false, None);
    let remote = restore::Key::new(true, Some("Editor"));
    let pid = restore::Key::new(true, Some("pid:42"));
    for opt in [None, Some("0"), Some("yes"), Some("1 ")] {
        assert!(!may_remember(&full, opt, |_| panic!("no property query")));
    }
    assert!(!may_remember(&pid, Some("1"), |_| panic!("no property query")));
    assert!(!may_remember(&remote, Some("1"), |_| None));
    assert!(!may_remember(&full, Some("1"), |_| Some(3)));
    assert!(!may_remember(&remote, Some("1"), |_| Some(1)));
    assert!(may_remember(&full, Some("1"), |iface| {
        assert_eq!(iface, SC);
        Some(4)
    }));
    assert!(may_remember(&remote, Some("1"), |iface| {
        assert_eq!(iface, RD);
        Some(2)
    }));

    let mut device = Options::new();
    let mut screen = Options::new();
    let opt = Restore::Remember(None);
    add_restore(&mut device, true, restore::Step::SelectDevices, opt);
    add_restore(&mut screen, true, restore::Step::SelectSources, opt);
    assert!(screen.is_empty());
    assert_eq!(device.len(), 1);
    assert!(matches!(&device["persist_mode"], Variant::U32(2)));
}

struct Bus(Child);

impl Drop for Bus {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

fn private_bus() -> (Bus, Connection, Portal) {
    let mut bus = Bus(Command::new("dbus-daemon")
        .args([
            "--session",
            "--nofork",
            "--nopidfile",
            "--print-address=1",
            "--address=unix:tmpdir=/tmp",
        ])
        .stdout(Stdio::piped())
        .spawn()
        .expect("install dbus-daemon to run the private portal fixture"));
    let mut address = String::new();
    BufReader::new(bus.0.stdout.take().unwrap())
        .read_line(&mut address)
        .unwrap();
    assert!(
        address.starts_with("unix:"),
        "dbus-daemon did not start a private Unix bus. Check stderr and the current UID's passwd entry."
    );
    let connection = || Builder::address(address.trim()).method_timeout(WAIT);
    let server = block_on(connection().name(DESTINATION).build()).unwrap();
    let conn = block_on(connection().build()).unwrap();
    (bus, server, Portal { conn, tokens: 0 })
}

#[test]
#[ignore = "requires dbus-daemon, runs on its own private bus"]
fn private_portal_fast_response_cancellation_and_timeout() {
    let (_bus, server, mut client) = private_bus();
    let rule = MatchRule::builder()
        .msg_type(zbus::message::Type::MethodCall)
        .interface(SC)
        .member("CreateSession")
        .path(OBJECT)
        .build()
        .unwrap();
    let mut calls = block_on(MessageStream::for_match_rule(rule, &server, None)).unwrap();
    let reply = std::thread::spawn(move || {
        let runtime = zruntime::SharedRuntime::current().unwrap();
        for code in [0_u32, 1] {
            let call = block_on(runtime.timeout(WAIT, calls.next())).unwrap().unwrap().unwrap();
            let options: HashMap<String, OwnedVariant> = call.body().deserialize().unwrap();
            let Variant::Str(token) = &*options["handle_token"] else {
                panic!("no token")
            };
            let header = call.header();
            let sender = header.sender().unwrap().as_str();
            let path = portal::request_path(sender, token.as_str());
            let results = HashMap::from([("session_handle", Variant::from(SESSION))]);
            // Deliberately emit before the method reply to exercise the
            // subscription order used by fast portal implementations.
            block_on(server.emit_signal(Some(sender), path.as_str(), REQUEST, "Response", &(code, results))).unwrap();
            block_on(server.reply(&header, &ObjectPath::try_from(path.as_str()).unwrap())).unwrap();
        }
        server
    });
    assert_eq!(client.create_session(SC).unwrap().as_str(), SESSION);
    assert!(client.create_session(SC).unwrap_err().contains("cancelled"));
    let _server = reply.join().unwrap();
    let unanswered = subscribe(&client.conn, OBJECT, REQUEST, "Response").unwrap();
    let err = await_response(unanswered, "Start", Duration::from_millis(25)).unwrap_err();
    assert!(err.contains("did not answer Start"), "{err}");
}

#[test]
#[ignore = "requires dbus-daemon, runs on its own private bus"]
fn private_portal_uses_cursor_capabilities_and_accepts_a_cancel_once() {
    let (_bus, server, mut client) = private_bus();
    let for_call = |iface: &str, member: &str| {
        let rule = MatchRule::builder()
            .msg_type(zbus::message::Type::MethodCall)
            .interface(iface)
            .member(member)
            .path(OBJECT)
            .build()
            .unwrap();
        block_on(MessageStream::for_match_rule(rule, &server, None)).unwrap()
    };
    let mut properties = for_call("org.freedesktop.DBus.Properties", "Get");
    let mut selects = for_call(SC, "SelectSources");
    let worker = std::thread::spawn(move || {
        let runtime = zruntime::SharedRuntime::current().unwrap();
        for (modes, persist) in [(1u32, false), (3u32, false), (3u32, true)] {
            let get = block_on(runtime.timeout(WAIT, properties.next()))
                .unwrap()
                .unwrap()
                .unwrap();
            let (iface, name): (String, String) = get.body().deserialize().unwrap();
            assert_eq!((iface.as_str(), name.as_str()), (SC, "AvailableCursorModes"));
            block_on(server.reply(&get.header(), &Variant::from(modes))).unwrap();
            let select = block_on(runtime.timeout(WAIT, selects.next()))
                .unwrap()
                .unwrap()
                .unwrap();
            let (session, options): (OwnedObjectPath, HashMap<String, OwnedVariant>) =
                select.body().deserialize().unwrap();
            assert_eq!(session.as_str(), SESSION);
            assert_eq!(options.contains_key("cursor_mode"), modes == 3);
            assert_eq!(options.contains_key("persist_mode"), persist);
            assert_eq!(options.contains_key("restore_token"), persist);
            if persist {
                assert!(matches!(&*options["persist_mode"], Variant::U32(2)));
                assert!(matches!(&*options["restore_token"], Variant::Str(s) if s.as_str() == "test-token"));
            }
            assert!(matches!(&*options["types"], Variant::U32(v) if *v == portal::SOURCE_WINDOW));
            let Variant::Str(token) = &*options["handle_token"] else {
                panic!("no token")
            };
            let header = select.header();
            let sender = header.sender().unwrap().as_str();
            let path = portal::request_path(sender, token.as_str());
            block_on(server.emit_signal(
                Some(sender),
                path.as_str(),
                REQUEST,
                "Response",
                &(1u32, Options::new()),
            ))
            .unwrap();
            block_on(server.reply(&header, &ObjectPath::try_from(path.as_str()).unwrap())).unwrap();
        }
    });
    for policy in [Restore::Once, Restore::Once, Restore::Remember(Some("test-token"))] {
        let session = OwnedObjectPath::try_from(SESSION).unwrap();
        let why = client.select_and_start(&session, true, false, policy).unwrap_err();
        assert!(why.contains("SelectSources") && why.contains("cancelled"), "{why}");
    }
    worker.join().unwrap();
}

#[test]
#[ignore = "requires dbus-daemon, runs on its own private bus"]
fn private_portal_stop_matches_only_the_bound_session() {
    let (_bus, server, client) = private_bus();
    let session = OwnedObjectPath::try_from(SESSION).unwrap();
    let stream = subscribe(&client.conn, OBJECT, GS, "Activated").unwrap();
    let (tx, rx) = std::sync::mpsc::channel();
    let listener = std::thread::spawn(move || {
        let runtime = zruntime::SharedRuntime::current().unwrap();
        block_on(runtime.timeout(WAIT, forward_shortcuts(stream.take(3), session, tx))).unwrap();
    });
    let emit = |path: &str, id: &str| {
        let payload = (ObjectPath::try_from(path).unwrap(), id, 100_u64, Options::new());
        block_on(server.emit_signal(None::<&str>, OBJECT, GS, "Activated", &payload)).unwrap();
    };
    emit("/other", monitor::STOP_SHORTCUT_ID);
    emit(SESSION, "unrelated");
    emit(SESSION, monitor::STOP_SHORTCUT_ID);
    listener.join().unwrap();
    assert_eq!(rx.into_iter().collect::<Vec<_>>(), vec![monitor::Signal::Stop]);
}

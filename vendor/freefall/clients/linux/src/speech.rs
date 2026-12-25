//! Optional local eSpeak. No shell, no speech daemon and no global stop command.

use freefall_client_core::speech::{Speech, Unavailable};
use std::io::Write;
use std::path::Path;
use std::process::{Child, Command, Stdio};

struct LocalVoice {
    executable: &'static str,
    player: Option<Child>,
}

pub fn open() -> Option<Box<dyn Speech>> {
    let executable = ["/usr/bin/espeak-ng", "/usr/bin/espeak"]
        .into_iter()
        .find(|path| Path::new(path).is_file())?;
    Some(Box::new(LocalVoice {
        executable,
        player: None,
    }))
}

fn player(executable: &str) -> Command {
    let mut command = Command::new(executable);
    command
        .arg("--stdin")
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        // AppImage's bundled libraries should never replace those of a
        // system speech engine.
        .env_remove("LD_LIBRARY_PATH")
        .env_remove("LD_PRELOAD")
        .env_remove("ESPEAK_DATA_PATH");
    command
}

impl Speech for LocalVoice {
    fn speak(&mut self, text: &str) -> Result<(), Unavailable> {
        self.stop();
        let mut child = player(self.executable).spawn().map_err(|_| Unavailable)?;
        let input = child.stdin.take();
        self.player = Some(child);
        // Reply text cannot become an option or appear in a process listing.
        // Dropping stdin signals the end of one bounded utterance.
        input
            .ok_or(Unavailable)?
            .write_all(text.as_bytes())
            .map_err(|_| Unavailable)
    }

    fn playing(&mut self) -> Result<bool, Unavailable> {
        let Some(child) = self.player.as_mut() else {
            return Ok(false);
        };
        match child.try_wait().map_err(|_| Unavailable)? {
            None => Ok(true),
            Some(status) => {
                self.player = None;
                if status.success() { Ok(false) } else { Err(Unavailable) }
            }
        }
    }

    fn stop(&mut self) {
        if let Some(mut child) = self.player.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

impl Drop for LocalVoice {
    fn drop(&mut self) {
        self.stop();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn speech_has_one_fixed_stdin_argument_and_no_text_on_the_command_line() {
        let cmd = player("/usr/bin/espeak-ng");
        assert_eq!(cmd.get_program(), "/usr/bin/espeak-ng");
        assert_eq!(cmd.get_args().collect::<Vec<_>>(), ["--stdin"]);
    }

    #[test]
    fn speech_missing_engine_is_reported_without_starting_another_backend() {
        let mut voice = LocalVoice {
            executable: "",
            player: None,
        };
        assert!(voice.speak("fixture").is_err());
        assert!(!voice.playing().unwrap());
        voice.stop();
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn speech_stop_reaps_only_the_owned_process() {
        // Two inert readers stand in for our player and an unrelated app.
        // Neither the system voice nor the audio server is touched.
        let reader = || {
            Command::new("/usr/bin/cat")
                .stdin(Stdio::piped())
                .stdout(Stdio::null())
                .spawn()
                .unwrap()
        };
        let mut own = LocalVoice {
            executable: "",
            player: Some(reader()),
        };
        let mut other = LocalVoice {
            executable: "",
            player: Some(reader()),
        };
        let pid = own.player.as_ref().unwrap().id();
        assert!(own.playing().unwrap());
        own.stop();
        assert!(!own.playing().unwrap());
        assert!(!Path::new(&format!("/proc/{pid}")).exists());
        assert!(other.playing().unwrap());
    }
}

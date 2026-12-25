//! Local SAPI voice. The COM apartment belongs exclusively to the speech worker.

use freefall_client_core::speech::{Speech, Unavailable};
use windows::Win32::Foundation::{WAIT_OBJECT_0, WAIT_TIMEOUT};
use windows::Win32::Media::Speech::{ISpVoice, SPF_ASYNC, SPF_IS_NOT_XML, SPF_PURGEBEFORESPEAK, SpVoice};
use windows::Win32::System::Com::{
    CLSCTX_INPROC_SERVER, COINIT_MULTITHREADED, CoCreateInstance, CoInitializeEx, CoUninitialize,
};
use windows::Win32::System::Threading::WaitForSingleObject;
use windows::core::PCWSTR;

struct Apartment;

impl Drop for Apartment {
    fn drop(&mut self) {
        // SAFETY: a successful CoInitializeEx on this same worker created it.
        unsafe { CoUninitialize() };
    }
}

struct Sapi {
    voice: ISpVoice,
    _apartment: Apartment, // dropped after the interface
}

pub fn open() -> Option<Box<dyn Speech>> {
    // SAFETY: the worker keeps this interface and its apartment on one thread.
    unsafe {
        CoInitializeEx(None, COINIT_MULTITHREADED).ok().ok()?;
        let apartment = Apartment;
        let voice = CoCreateInstance(&SpVoice, None, CLSCTX_INPROC_SERVER).ok()?;
        Some(Box::new(Sapi {
            voice,
            _apartment: apartment,
        }))
    }
}

impl Speech for Sapi {
    fn speak(&mut self, text: &str) -> Result<(), Unavailable> {
        let wide: Vec<u16> = text.encode_utf16().chain([0]).collect();
        let flags = (SPF_ASYNC.0 | SPF_IS_NOT_XML.0) as u32;
        // SAFETY: the terminated buffer lives through Speak. SAPI copies
        // queued text, and IS_NOT_XML keeps reply markup literal.
        unsafe { self.voice.Speak(PCWSTR(wide.as_ptr()), flags, None) }.map_err(|_| Unavailable)
    }

    fn playing(&mut self) -> Result<bool, Unavailable> {
        // SAFETY: the voice owns this event for the lifetime of the interface.
        unsafe {
            let event = self.voice.SpeakCompleteEvent();
            if event.is_invalid() {
                return Err(Unavailable);
            }
            match WaitForSingleObject(event, 0) {
                WAIT_OBJECT_0 => Ok(false),
                WAIT_TIMEOUT => Ok(true),
                _ => Err(Unavailable),
            }
        }
    }

    fn stop(&mut self) {
        let flags = (SPF_ASYNC.0 | SPF_PURGEBEFORESPEAK.0) as u32;
        // SAFETY: null with PURGEBEFORESPEAK cancels only this voice's queue.
        unsafe {
            let _ = self.voice.Speak(PCWSTR::null(), flags, None);
        }
    }
}

// SPDX-License-Identifier: GPL-3.0-or-later
//! Run the same Rattle program from Blender and from the stand-alone tool.
//! Each call owns its output. Never redirect Blender's process-wide stdout.
#![allow(dead_code)]
use std::cell::RefCell;


const MAX_OUTPUT: usize = 128 * 1024 * 1024;
thread_local! {
    static RESPONSE: RefCell<String> = const { RefCell::new(String::new()) };
}

struct Sink<'a>(&'a mut String);

impl std::fmt::Write for Sink<'_> {
    fn write_str(&mut self, chunk: &str) -> std::fmt::Result {
        if chunk.len() > MAX_OUTPUT - self.0.len() {
            return Err(std::fmt::Error);
        }
        self.0.push_str(chunk);
        Ok(())
    }
}

macro_rules! println {
    ($($item:tt)*) => {{
        use ::std::fmt::Write as _;
        $crate::RESPONSE.with(|out| {
            writeln!($crate::Sink(&mut out.borrow_mut()), $($item)*)
                .expect("Polaris output exceeds the per-request limit")
        })
    }};
}

include!("main.rs");
mod bridge;
mod panel;
mod stack;

#[repr(C)]
pub struct Reply {
    data: *const u8,
    len: usize,
    rejected: i32,
}

// Blender holds the input string throughout the call. Return a handle whose
// only owner is the calling C++ function, including when Python raises.
#[no_mangle]
pub unsafe extern "C" fn polaris_evaluate(
    data: *const u8, len: usize, reply: *mut Reply,
) -> *mut String {
    if data.is_null() || reply.is_null() || len == 0 || len > 32 * 1024 * 1024 {
        return std::ptr::null_mut();
    }
    let Ok(text) = std::str::from_utf8(std::slice::from_raw_parts(data, len)) else {
        return std::ptr::null_mut();
    };
    let result = std::panic::catch_unwind(|| evaluate(text));
    let output = RESPONSE.with(|slot| slot.take());
    let (result, rejected) = match result {
        Ok(_) if output.ends_with("end\n") => (Box::new(output), 0),
        Err(payload) => {
            // Preserve domain errors. Do not expose a source path or a partial stream.
            let reason = payload.downcast_ref::<&str>().copied()
                .or_else(|| payload.downcast_ref::<String>().map(String::as_str))
                .unwrap_or("The model could not be evaluated");
            let text: String = reason.chars().take(512).filter(|c| !c.is_control()).collect();
            (Box::new(text), 1)
        }
        _ => return std::ptr::null_mut(),
    };
    reply.write(Reply { data: result.as_ptr(), len: result.len(), rejected });
    Box::into_raw(result)
}

#[no_mangle]
pub unsafe extern "C" fn polaris_release_reply(handle: *mut String) {
    if !handle.is_null() {
        drop(Box::from_raw(handle));
    }
}

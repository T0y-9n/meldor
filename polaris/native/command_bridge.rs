// SPDX-License-Identifier: GPL-3.0-or-later
//! The live editor accepts only geometry commands. File I/O belongs to the CLI.
use std::cell::RefCell;

use crate::{command, command_text};

const MAX_TEXT: usize = 256 * 1024;
const MAX_LINES: usize = 4096;
const MAX_POINTS: usize = 262_144;
const MAX_CORNERS: usize = 1_048_576;

struct Cached {
    script: Vec<u8>,
    session: command::Session,
}

thread_local! {
    // The full source is always sufficient for undo, reopen and edits to earlier lines.
    // A single exact prefix can avoid replaying the geometry behind every keystroke.
    static LAST: RefCell<Option<Cached>> = const { RefCell::new(None) };
}

fn fail(index: usize, reason: &str) {
    println!("error {} {}", index, reason);
}

fn within_limits(s: &command::Session) -> bool {
    let mut points = 0;
    let mut corners = 0;
    for o in &s.objects {
        points += o.positions.len();
        corners += o.corners.len();
    }
    s.objects.len() <= 128 && points <= MAX_POINTS && corners <= MAX_CORNERS
}

pub fn execute(input: &[u8]) {
    if input.is_empty() || input.len() > MAX_TEXT || !input.ends_with(b"\n")
        || std::str::from_utf8(input).is_err() || input.contains(&0)
    {
        return fail(0, "invalid_script");
    }
    if input.iter().filter(|&&b| b == b'\n').count() > MAX_LINES {
        return fail(0, "line_limit");
    }
    // Never execute a previously cached request merely because a file is open.
    let cached = LAST.with(|cell| cell.take()).filter(|prev| {
        if !input.starts_with(&prev.script) || prev.session.ended {
            return false;
        }
        let rest = &input[prev.script.len()..];
        // A continued custom mesh needs its open builder. Re-evaluate that case.
        !rest.split(|&b| b == b'\n')
            .find_map(|l| command_text::words(l).into_iter().next())
            .is_some_and(|word| word == b"v" || word == b"f")
    });
    let (mut s, start) = match cached {
        Some(prev) => (prev.session, prev.script.len()),
        None => (command::session(), 0),
    };
    let read_nothing = |_: &[u8]| -> Option<Vec<u8>> { None };
    for line in input[start..].split_inclusive(|&b| b == b'\n') {
        let text = &line[..line.len() - 1];
        let words = command_text::words(text);
        if let Some(word) = words.first() {
            if s.ended {
                return fail(s.lines + 1, "after_end");
            }
            if word == b"save" || word == b"load" {
                return fail(s.lines + 1, "file_command_in_scene");
            }
        }
        if s.ended {
            continue;
        }
        command::step(&mut s, text, &read_nothing);
        if s.status != command::RUN_DONE {
            break;
        }
        if !within_limits(&s) {
            return fail(s.lines, "scene_limit");
        }
    }
    command::finish(&mut s);
    let report = String::from_utf8_lossy(&s.report);
    if s.status != command::RUN_DONE {
        let message = report.lines()
            .find(|l| l.starts_with("failed ") || l.starts_with("error "))
            .unwrap_or("error 0 failed");
        println!("error {}", message);
        return;
    }
    if !within_limits(&s) {
        return fail(s.lines, "scene_limit");
    }
    if let Some(line) = report.lines().find(|l| l.contains(" passed=false")) {
        println!("error {}", line);
        return;
    }
    // One length-independent JSON array per field. No text from a command can
    // inject a record: identifiers are checked ASCII, all other fields numeric.
    println!("recipe 1 {}", s.objects.len());
    for obj in &s.objects {
        println!("mesh {} {}", String::from_utf8_lossy(&obj.name), obj.slots.len());
        println!("{:?}", obj.positions);
        println!("{:?}", obj.face_starts);
        println!("{:?}", obj.corners);
        println!("{:?}", obj.materials);
        println!("{:?}", obj.uvs);
        println!("{:?}", obj.sharp);
        println!("{:?}", obj.seams);
        println!("{:?}", obj.smooth);
        println!("{:?}", obj.normals);
        println!("{:?}", obj.face_sources);
        for mat in &obj.slots {
            println!("slot {}", String::from_utf8_lossy(&mat.name));
            println!("{:?}", mat.color);
            println!("{:?}", [mat.metallic, mat.roughness]);
        }
    }
    println!("report\n{}", report.trim_end());
    // Do not replay a prior footer when adding a line. A final mesh may have
    // produced its own report while finish() was closing the mesh builder.
    if let Some(i) = report.rfind("end status=") {
        s.report.truncate(i);
        LAST.with(|cell| cell.replace(Some(Cached { script: input.to_vec(), session: s })));
    }
}

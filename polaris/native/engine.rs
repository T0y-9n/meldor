// SPDX-License-Identifier: GPL-3.0-or-later
//! Run the same Rattle program from Blender and from the stand-alone tool.
//! Each call owns its output. Never redirect Blender's process-wide stdout.
#![allow(dead_code)]
use std::cell::{Cell, RefCell};


const MAX_OUTPUT: usize = 128 * 1024 * 1024;
// Nine linear RGBA maps and a mask need up to 194 MiB in base64 at 1024².
// Only a material bake may use the larger reply. Each thread owns its limit.
const MAX_MATERIAL_OUTPUT: usize = 208 * 1024 * 1024;
thread_local! {
    static OUTPUT_LIMIT: Cell<usize> = const { Cell::new(MAX_OUTPUT) };
    static RESPONSE: RefCell<String> = const { RefCell::new(String::new()) };
}

struct Sink<'a>(&'a mut String);

impl std::fmt::Write for Sink<'_> {
    fn write_str(&mut self, chunk: &str) -> std::fmt::Result {
        if chunk.len() > OUTPUT_LIMIT.get().saturating_sub(self.0.len()) {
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
mod command_bridge;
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
    run_reply(reply, || {
        if text.split_ascii_whitespace().take(3).eq(["materialnodes", "1", "bake"]) {
            OUTPUT_LIMIT.set(MAX_MATERIAL_OUTPUT);
        }
        evaluate(text);
    })
}

/// The header never contains the model itself. Both borrowed slices belong
/// to immutable Python arguments and may only be read during this call.
#[no_mangle]
pub unsafe extern "C" fn polaris_evaluate_binary(
    header: *const u8, header_len: usize, data: *const u8, len: usize, reply: *mut Reply,
) -> *mut String {
    if header.is_null() || data.is_null() || reply.is_null()
        || header_len == 0 || header_len > 270_336 || len > 512 * 1024 * 1024
    {
        return std::ptr::null_mut();
    }
    let Ok(command) = std::str::from_utf8(std::slice::from_raw_parts(header, header_len)) else {
        return std::ptr::null_mut();
    };
    if !command.bytes().all(|c| (32..=126).contains(&c)) {
        return std::ptr::null_mut();
    }
    if matches!(command, "uv_curved_indexed 1" | "uv_curved_indexed 2" | "uv_edge_faces 1" | "uv_edge_faces 2" | "uv_edge_geometry 1" | "uv_indexed 1" | "uv_indexed 2" | "uv_offset 1" | "uv_triangles 1" | "uv_planar 1") {
        let input = std::slice::from_raw_parts(data, len);
        return run_checked_reply(reply, || {
            let result = uv_reply(command, input).ok_or("Invalid UV batch")?;
            println!("{}", result);
            println!("end");
            Ok(())
        });
    }
    if matches!(command, "commands 1" | "commands 2") {
        let input = std::slice::from_raw_parts(data, len);
        return run_checked_reply(reply, || {
            command_bridge::execute(input, command == "commands 2")?;
            println!("end");
            Ok(())
        });
    }
    if command == "bloom 1" {
        let input = std::slice::from_raw_parts(data, len);
        return run_reply(reply, || {
            material_bloom_io::binary(input);
            println!("end");
        });
    }
    if command == "displacemaps 1" {
        let input = std::slice::from_raw_parts(data, len);
        return run_reply(reply, || {
            displace_io::binary(input);
            println!("end");
        });
    }
    if command == "materialmaps 1" {
        let input = std::slice::from_raw_parts(data, len);
        return run_reply(reply, || {
            material_io::binary(input);
            println!("end");
        });
    }
    let mut tokens = command.split_ascii_whitespace();
    if tokens.next() != Some("glbcheck") {
        return std::ptr::null_mut();
    }
    let input = std::slice::from_raw_parts(data, len);
    run_reply(reply, || {
        // At most 20 control words, 128 names and one sentinel for overflow.
        let args: Vec<_> = tokens.take(149).collect();
        glb_check_io::run(&args, input);
        println!("end");
    })
}

unsafe fn run_reply<F: FnOnce() + std::panic::UnwindSafe>(reply: *mut Reply, job: F) -> *mut String {
    run_checked_reply(reply, || {
        job();
        Ok(())
    })
}

unsafe fn run_checked_reply<F>(reply: *mut Reply, job: F) -> *mut String
where
    F: FnOnce() -> Result<(), &'static str> + std::panic::UnwindSafe,
{
    let result = std::panic::catch_unwind(job);
    OUTPUT_LIMIT.set(MAX_OUTPUT);
    let output = RESPONSE.with(|slot| slot.take());
    let (result, rejected) = match result {
        Ok(Err(reason)) => (Box::new(reason.to_owned()), 1),
        Ok(Ok(())) if output.ends_with("end\n") => (Box::new(output), 0),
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

mod geometry_accel;
mod merge_by_distance;

// SAFETY: the host owns n tightly packed float3s, n mask bytes and n writable
// i32 slots in three disjoint buffers for the duration of this call.
#[no_mangle]
pub unsafe extern "C" fn meldor_node_targets(
    xyz: *const [f32;3], mask: *const u8, n: i32, distance: f32, result: *mut i32
) -> i32 {
    if n<2 || n as usize>merge_by_distance::MAX_ELEMENTS ||
        xyz.is_null() || mask.is_null() || result.is_null() {return -1;}
    std::panic::catch_unwind(|| {
        let count=n as usize;
        let points=std::slice::from_raw_parts(xyz,count);
        let chosen:Vec<bool>=std::slice::from_raw_parts(mask,count).iter().map(|&m|m!=0).collect();
        let Some(target)=merge_by_distance::node_all_targets(points,&chosen,distance) else {return -1;};
        if target.len()!=count {return -1;}
        let mut removed=0;
        for (v,&t) in target.iter().enumerate() {
            if t>v || target[t]!=t {return -1;}
            if v!=t {
                if !chosen[v] || !chosen[t] {return -1;}
                removed+=1;
            }
        }
        for (i,&t) in target.iter().enumerate() {result.add(i).write(t as i32);}
        removed
    }).unwrap_or(-1)
}

mod curve_edit;

// SAFETY: the caller owns n contiguous BPoint or BezTriple records exclusively.
// vec starts the record. Only the selection byte and the three coordinates of
// each vector are accessed. Never read record padding or the fourth component.
#[no_mangle]
pub unsafe extern "C" fn meldor_curve_smooth(
    data: *mut u8, n: i32, stride: usize, selection: usize, bezier: i32, cyclic: i32,
) -> i32 {
    let vectors = if bezier != 0 { 3usize } else { 1usize };
    if data.is_null() || n < 3 || stride > 512 || selection >= stride || selection < vectors * 12 {
        return -1;
    }
    let n = n as usize;
    let middle = if bezier != 0 { 12 } else { 0 };
    let read = |i: usize| {
        data.add(i * stride + middle).cast::<[f32; 3]>().read_unaligned()
    };
    let first = read(0);
    let mut prev = if cyclic != 0 { read(n - 1) } else { first };
    let mut cur = first;
    let mut changed = 0;
    for i in 0..n {
        let next = if i + 1 < n { read(i + 1) } else { first };
        let rec = data.add(i * stride);
        if (cyclic != 0 || (i > 0 && i + 1 < n)) && rec.add(selection).read() & 1 != 0 {
            let delta = curve_edit::smooth_delta32(prev, cur, next);
            for v in 0..vectors {
                let xyz = rec.add(v * 12).cast::<[f32; 3]>();
                let p = xyz.read_unaligned();
                xyz.write_unaligned([p[0] + delta[0], p[1] + delta[1], p[2] + delta[2]]);
            }
            changed = 1;
        }
        prev = cur;
        cur = next;
    }
    changed
}

mod mirror_topology;

// The host supplies disjoint buffers of n cache entries and n trivially
// copyable MDeformVert records. No pointer into a weight row escapes.
#[no_mangle]
pub unsafe extern "C" fn meldor_mirror_topology(
    table: *const isize, records: *mut u8, n: i32, missing: *mut i32,
) -> i32 {
    if table.is_null() || records.is_null() || missing.is_null() || n <= 0 {
        return -1;
    }
    let map = std::slice::from_raw_parts(table, n as usize);
    let (pairs, failed) = mirror_topology::topology_counts(map);
    if pairs < 0 { return -1; }
    let rows = records.cast::<std::mem::MaybeUninit<[u8; 16]>>();
    for (i, &j) in map.iter().enumerate() {
        if j > i as isize {
            std::ptr::swap_nonoverlapping(rows.add(i), rows.add(j as usize), 1);
        }
    }
    missing.write(failed);
    pairs
}

mod smooth_edit;

// The editor owns two distinct arrays of n floats and a compact list of
// participating vertices. Indices reference the current BMesh only.
#[no_mangle]
pub unsafe extern "C" fn meldor_smooth_edit_pass(
    prev: *const f32, next: *mut f32, n: usize,
    rows: *const u32, count: usize, offsets: *const usize,
    neighbors: *const u32, links: usize, factor: f32, expand: f32,
) {
    use std::slice::{from_raw_parts, from_raw_parts_mut};
    smooth_edit::smooth_pass(from_raw_parts(prev, n), from_raw_parts_mut(next, n),
        from_raw_parts(rows, count), from_raw_parts(offsets, count+1),
        from_raw_parts(neighbors, links), factor, expand);
}

mod weight_levels;

// The editor passes one nonempty MDeformWeight row and its distinct
// read-only group mask. The caller checks the layout at compile time.
#[no_mangle]
pub unsafe extern "C" fn meldor_weight_levels(
    entries: *mut weight_levels::Entry, count: usize,
    enabled: *const bool, groups: usize, offset: f32, gain: f32,
) {
    use std::slice::{from_raw_parts, from_raw_parts_mut};
    weight_levels::levels(from_raw_parts_mut(entries, count),
                          from_raw_parts(enabled, groups), offset, gain);
}

mod python_random;

// SAFETY: the caller provides n native uint32s and space for n blocks of five
// doubles. Python byte strings need not be aligned for either type.
#[no_mangle]
pub unsafe extern "C" fn meldor_uv_random_batch(p: *const u8, n: usize, out: *mut u8) -> bool {
    if p.is_null() || out.is_null() || n == 0 || n > 65536 {
        return false;
    }
    let mut seeds = Vec::with_capacity(n);
    for i in 0..n {
        seeds.push(std::ptr::read_unaligned(p.add(4 * i).cast::<u32>()));
    }
    let values = python_random::first_fives(&seeds);
    if values.len() != n {
        return false;
    }
    std::ptr::copy_nonoverlapping(values.as_ptr().cast::<u8>(), out, 40 * n);
    true
}

mod corner_order;

// SAFETY: out must hold the three triangle and four quad indices, in that order.
#[no_mangle]
pub unsafe extern "C" fn meldor_corner_order(way: u32, out: *mut u8) -> bool {
    if out.is_null() || way > 2 {
        return false;
    }
    let r = corner_order::turn(&vec![vec![0u8, 1, 2], vec![0u8, 1, 2, 3]],
                               &vec![true, true], way as usize);
    if r.status != corner_order::STATUS_DONE {
        return false;
    }
    std::ptr::copy_nonoverlapping(r.values[0].as_ptr(), out, 3);
    std::ptr::copy_nonoverlapping(r.values[1].as_ptr(), out.add(3), 4);
    true
}

mod bone_parent;

#[repr(C)]
pub struct ParentRow {
    head: [f32; 3],
    tail: [f32; 3],
    head_radius: f32,
    tail_radius: f32,
    parent: i32,
    flags: u32,
}

const CONNECTED: u32 = 1;
const EDITABLE: u32 = 2;
const TIP: u32 = 4;

// SAFETY: the editor owns count contiguous, initialized, exclusive rows.
// Only publish results once the entire tree has passed validation.
#[no_mangle]
pub unsafe extern "C" fn meldor_connect_parent(
    data: *mut ParentRow, count: i32, active: i32,
) -> bool {
    if data.is_null() || count <= 0 || count as usize > bone_parent::MOST_BONES
        || active < 0 || active >= count {
        return false;
    }
    let rows = std::slice::from_raw_parts_mut(data, count as usize);
    let mut bones = Vec::with_capacity(rows.len());
    for (i, r) in rows.iter().enumerate() {
        if r.parent < -1 || r.parent >= count || r.flags & !(CONNECTED | EDITABLE | TIP) != 0 {
            return false;
        }
        let edit = r.flags & EDITABLE != 0;
        // Blender uses BONE_SELECTED, which can differ from the endpoint bits.
        // Preserve the actual tip separately unless the kernel clears it.
        bones.push(bone_parent::Bone {
            name: i.to_string(), head: r.head, tail: r.tail, roll: 0.0,
            parent: (r.parent >= 0).then_some(r.parent as usize),
            connected: r.flags & CONNECTED != 0, hidden: false, locked: false,
            ends: [edit, edit || r.flags & TIP != 0],
            head_radius: r.head_radius, tail_radius: r.tail_radius,
        });
    }
    let result = bone_parent::make_parent(&bones, active as usize, true);
    if result.status != bone_parent::STATUS_DONE || result.bones.len() != rows.len()
        || result.bones.iter().any(|b| b.parent.is_some_and(|p| p >= rows.len())
            || b.head.iter().chain(&b.tail).any(|x| !x.is_finite())) {
        return false;
    }
    for (r, b) in rows.iter_mut().zip(&result.bones) {
        r.head = b.head;
        r.tail = b.tail;
        r.head_radius = b.head_radius;
        r.parent = b.parent.map_or(-1, |p| p as i32);
        let tip = if b.ends[1] { r.flags & TIP } else { 0 };
        r.flags = tip | (b.connected as u32);
    }
    true
}

mod shape_transform;

// SAFETY: matrix points to four column-major float4 columns. The caller owns
// the contiguous slice of count float3 positions exclusively for this call.
#[no_mangle]
pub unsafe extern "C" fn meldor_transform_key(matrix: *const f32, data: *mut f32, count: i32) {
    if matrix.is_null() || data.is_null() || count <= 0 {
        return;
    }
    let m = matrix.cast::<[[f32; 4]; 4]>().read_unaligned();
    let xyz = |v: [f32; 4]| [v[0], v[1], v[2]];
    let points = std::slice::from_raw_parts_mut(data.cast::<[f32; 3]>(), count as usize);
    shape_transform::carry(&[xyz(m[0]), xyz(m[1]), xyz(m[2])], xyz(m[3]), points);
}

mod planar;
use std::slice::{from_raw_parts, from_raw_parts_mut};
// SAFETY: the scratch buffer holds nv writable packed positions and does
// not alias the four read-only arrays. They contain nf+1, nc, nf, nf items.
#[no_mangle]
pub unsafe extern "C" fn meldor_planar(
    p: *mut [f32; 3],
    nv: usize,
    starts: *const usize,
    corners: *const usize,
    nc: usize,
    normals: *const [f32; 3],
    centres: *const [f32; 3],
    nf: usize,
    factor: f32,
    repeat: usize,
) -> i32 {
    if p.is_null()
        || starts.is_null()
        || corners.is_null()
        || normals.is_null()
        || centres.is_null()
        || nf == 0
        || nv == 0
        || nc == 0
        || nf > nc / 4
        || nv > i32::MAX as usize
        || nc > i32::MAX as usize
    {
        return 0;
    }
    planar::project_faces(
        from_raw_parts_mut(p, nv),
        from_raw_parts(starts, nf + 1),
        from_raw_parts(corners, nc),
        from_raw_parts(normals, nf),
        from_raw_parts(centres, nf),
        factor,
        repeat,
    ) as i32
}

mod weight_falloff;

// SAFETY: the modifier owns the initialized scratch array exclusively for
// this call. Unsupported modes leave every element untouched.
#[no_mangle]
pub unsafe extern "C" fn meldor_weight_falloff(
    weights: *mut f32,
    count: i32,
    mode: i32,
    invert: i32,
) -> i32 {
    if weights.is_null() || count <= 0 || count as usize > isize::MAX as usize / 4 {
        return 0;
    }
    weight_falloff::map(
        from_raw_parts_mut(weights, count as usize),
        mode,
        invert != 0,
    ) as i32
}

mod mask_group;

#[repr(C)]
pub struct MaskRow {
    entries: *const weight_levels::Entry,
    count: i32,
    flag: std::mem::MaybeUninit<i32>,
}

// SAFETY: the host owns n read-only deform rows, and two separate writable
// arrays of length n. A row with no entries may have a null data pointer.
// Output arrays are uninitialized. A refusal makes the caller refill both.
#[no_mangle]
pub unsafe extern "C" fn meldor_mask_group(
    rows: *const MaskRow,
    n: i32,
    group: i32,
    threshold: f32,
    invert: i32,
    selected: *mut bool,
    indices: *mut i32,
) -> i32 {
    if n <= 0 || group < 0 || rows.is_null() || selected.is_null() || indices.is_null()
        || n as usize > isize::MAX as usize / std::mem::size_of::<MaskRow>()
    {
        return -1;
    }
    let mut next = 0;
    for i in 0..n as usize {
        let row = rows.add(i);
        let count = (*row).count;
        let entries = if count == 0 {
            &[][..]
        } else {
            if count < 0 || (*row).entries.is_null()
                || count as usize > isize::MAX as usize / std::mem::size_of::<weight_levels::Entry>()
            {
                return -1;
            }
            std::slice::from_raw_parts((*row).entries, count as usize)
        };
        let keep = mask_group::selected(entries, group as u32, threshold, invert != 0);
        selected.add(i).write(keep);
        indices.add(i).write(mask_group::index(keep, &mut next));
    }
    next
}

mod stretch_points;

// SAFETY: the modifier supplies exclusive access to count contiguous
// float[3] vertices. A refused call leaves the array untouched.
#[no_mangle]
pub unsafe extern "C" fn meldor_stretch_points(
    xyz: *mut [f32; 3],
    count: i32,
    axis: i32,
    locked: u32,
    lower: f32,
    upper: f32,
    factor: f32,
) -> i32 {
    if count <= 0 || xyz.is_null() || count as usize > isize::MAX as usize / 12 {
        return 0;
    }
    let points = std::slice::from_raw_parts_mut(xyz, count as usize);
    stretch_points::stretch(points, axis as usize, locked, lower, upper, factor) as i32
}

// SAFETY: the modifier supplies exclusive access to count contiguous
// float[3] vertices. A refused call leaves the array untouched.
#[no_mangle]
pub unsafe extern "C" fn meldor_taper_points(
    xyz: *mut [f32; 3],
    count: i32,
    axis: i32,
    locked: u32,
    lower: f32,
    upper: f32,
    factor: f32,
) -> i32 {
    if count <= 0 || xyz.is_null() || count as usize > isize::MAX as usize / 12 {
        return 0;
    }
    let points = std::slice::from_raw_parts_mut(xyz, count as usize);
    stretch_points::taper(points, axis as usize, locked, lower, upper, factor) as i32
}

// SAFETY: the modifier supplies exclusive access to count contiguous
// float[3] vertices. A refused call leaves the array untouched.
#[no_mangle]
pub unsafe extern "C" fn meldor_bend_points(
    xyz: *mut [f32; 3],
    count: i32,
    axis: i32,
    locked: u32,
    lower: f32,
    upper: f32,
    factor: f32,
) -> i32 {
    if count <= 0 || xyz.is_null() || count as usize > isize::MAX as usize / 12 {
        return 0;
    }
    let points = std::slice::from_raw_parts_mut(xyz, count as usize);
    stretch_points::bend(points, axis as usize, locked, lower, upper, factor) as i32
}

fn affine(a: [[f32; 4]; 4]) -> Option<constraints::Place> {
    if a[0][3] != 0.0 || a[1][3] != 0.0 || a[2][3] != 0.0 || a[3][3] != 1.0 {
        return None;
    }
    let xyz = |v: [f32; 4]| [v[0], v[1], v[2]];
    Some(constraints::Place {
        matrix: [xyz(a[0]), xyz(a[1]), xyz(a[2])],
        location: xyz(a[3]),
    })
}

fn columns(p: &constraints::Place) -> [[f32; 4]; 4] {
    let col = |v: [f32; 3], w| [v[0], v[1], v[2], w];
    let m = p.matrix;
    [col(m[0], 0.0), col(m[1], 0.0), col(m[2], 0.0), col(p.location, 1.0)]
}

// SAFETY: output points to three writable ints, in vertex, edge, face order.
// The original evaluator handles settings outside the supported frame range.
#[no_mangle]
pub unsafe extern "C" fn meldor_build_counts(
    points: i32, edges: i32, faces: i32, frame: f32, start: f32, length: f32,
    reverse: i32, output: *mut [i32; 3],
) -> i32 {
    if output.is_null() || points < 0 || edges < 0 || faces < 0 ||
        !(frame.abs() <= build::MOST_FRAME && start.abs() <= build::MOST_FRAME &&
          length >= 1.0 && length <= build::MOST_FRAME) {
        return 0;
    }
    let settings = build::BuildSettings {
        start, length, reverse: reverse != 0, ..build::build_settings()
    };
    let fraction = build::share(frame, &settings);
    let counts = [points, edges, faces].map(|n| build::part(n as usize, fraction) as i32);
    unsafe { output.write_unaligned(counts); }
    1
}

// SAFETY: The caller lends a contiguous span of count float3 positions
// for this call and reserves three writable floats for the result.
// Use one deterministic chunk only. Larger meshes retain parallel evaluation.
#[no_mangle]
pub unsafe extern "C" fn meldor_origin_median(positions: *const [f32; 3],
                                              count: i32,
                                              output: *mut [f32; 3]) -> i32 {
    if positions.is_null() || output.is_null() || count <= 0 ||
        count as usize > origin_set::RUN || !positions.is_aligned() {
        return 0;
    }
    let points = unsafe { std::slice::from_raw_parts(positions, count as usize) };
    let center = origin_set::median(points);
    if !center.iter().all(|x| x.is_finite()) {
        return 0;
    }
    unsafe { output.write_unaligned(center); }
    1
}

// SAFETY: Non-null pointers address four columns of four floats for this call.
// Inputs are copied before writing. A zero return leaves the output untouched.
#[no_mangle]
pub unsafe extern "C" fn meldor_object_parent_inverse(input: *const [[f32; 4]; 4],
                                                       output: *mut [[f32; 4]; 4]) -> i32 {
    if input.is_null() || output.is_null() {
        return 0;
    }
    let Some(p) = affine(unsafe { input.read_unaligned() }) else { return 0; };
    let Some(inv) = object_parent::parent_inverse(&p) else { return 0; };
    unsafe { output.write_unaligned(columns(&inv)) };
    1
}

// SAFETY: Same matrix layout as above. A null armature denotes an object owner.
#[no_mangle]
pub unsafe extern "C" fn meldor_child_of_inverse(parent: *const [[f32; 4]; 4],
                                                 armature: *const [[f32; 4]; 4],
                                                 output: *mut [[f32; 4]; 4]) -> i32 {
    if parent.is_null() || output.is_null() {
        return 0;
    }
    let Some(p) = affine(unsafe { parent.read_unaligned() }) else { return 0; };
    let rig = if armature.is_null() {
        None
    } else {
        let Some(a) = affine(unsafe { armature.read_unaligned() }) else { return 0; };
        Some(a)
    };
    // The evaluator already filtered the channels and resolved the target space.
    let channels = constraint_more::ChildOf {
        location: [true; 3], rotation: [true; 3], scale: [true; 3],
        order: rotation::MODE_XYZ, inverse: child_of_inverse::cleared(),
    };
    let result = child_of_inverse::set_inverse(&p, &channels, rig.as_ref());
    if result.status != child_of_inverse::STATUS_DONE {
        return 0;
    }
    let inv = result.inverse;
    // Avoid amplifying rounding errors when converting back to the owner's space.
    let want = rig.unwrap_or_else(child_of_inverse::cleared);
    let basis = rotation::times(&p.matrix, &inv.matrix);
    let pos = constraints::carried_in_pairs(&p.matrix, inv.location, p.location);
    for row in 0..3 {
        let mut magnitude = p.location[row].abs();
        for column in 0..3 {
            magnitude += (p.matrix[column][row] * inv.location[column]).abs();
            if !((basis[column][row] - want.matrix[column][row]).abs() <= 1e-6) {
                return 0;
            }
        }
        if !(magnitude * f32::EPSILON <= 5e-6 && (pos[row] - want.location[row]).abs() <= 1e-5) {
            return 0;
        }
    }
    unsafe { output.write_unaligned(columns(&inv)) };
    1
}

// SAFETY: knots is an immutable array of count initialized knot values.
// previous is -1 for the first sample, then the last result for this array.
#[no_mangle]
pub unsafe extern "C" fn meldor_curve_span(
    knots: *const f32, count: i32, t: f32, previous: i32,
) -> i32 {
    if knots.is_null() || count < 2 || count as usize > isize::MAX as usize / 4 {
        return -1;
    }
    curve_edit::curve_span(std::slice::from_raw_parts(knots, count as usize), t, previous)
}

mod displace_axis;

// SAFETY: points is writable and exclusive for count triples. A non-null
// matrix row contains three readable floats. Copy it before borrowing points.
#[no_mangle]
pub unsafe extern "C" fn meldor_displace_axis(
    xyz: *mut [f32; 3], count: i32, axis: i32, midlevel: f32, strength: f32,
    world_row: *const [f32; 3],
) -> i32 {
    if count <= 0 || xyz.is_null() || count as usize > isize::MAX as usize / 12 {
        return 0;
    }
    let row = if world_row.is_null() { None } else { Some(*world_row) };
    let points = std::slice::from_raw_parts_mut(xyz, count as usize);
    displace_axis::axis_offset(points, axis as usize, midlevel, strength, row) as i32
}

mod displace_normal;

// SAFETY: xyz is exclusively writable for count triples. normals is a
// separate, read-only span of count triples provided by the mesh.
#[no_mangle]
pub unsafe extern "C" fn meldor_displace_normal(
    xyz: *mut [f32; 3], normals: *const [f32; 3], count: i32, distance: f32,
) -> i32 {
    if count <= 0 || xyz.is_null() || normals.is_null() || count as usize > isize::MAX as usize / 12 {
        return 0;
    }
    let points = std::slice::from_raw_parts_mut(xyz, count as usize);
    let vectors = std::slice::from_raw_parts(normals, count as usize);
    displace_normal::normal_offset(points, vectors, distance) as i32
}

mod smooth_modifier;

// SAFETY: positions and the two zeroed scratch arrays have n exclusive elements.
// The m edges are read-only and separate. The host frees both arrays immediately.
#[no_mangle]
pub unsafe extern "C" fn meldor_smooth_modifier(
    xyz: *mut [f32; 3], n: i32, edges: *const [i32; 2], m: i32,
    sums: *mut [f32; 3], counts: *mut u32, axes: u32, factor: f32, repeat: i32,
) -> i32 {
    if n <= 0 || m < 0 || repeat < 0 || xyz.is_null() || sums.is_null() || counts.is_null()
        || (m > 0 && edges.is_null()) || n as usize > isize::MAX as usize / 12
        || m as usize > isize::MAX as usize / 8 { return 0; }
    let pairs = if m == 0 { &[] } else { std::slice::from_raw_parts(edges, m as usize) };
    smooth_modifier::smooth(
        std::slice::from_raw_parts_mut(xyz, n as usize), pairs,
        std::slice::from_raw_parts_mut(sums, n as usize),
        std::slice::from_raw_parts_mut(counts, n as usize), axes, factor, repeat as u32,
    ) as i32
}

mod nurbs_patch;

// SAFETY: host supplies packed control points, active knots and a separate
// output of rows * cols positions. On rejection it recomputes all positions.
#[no_mangle]
pub unsafe extern "C" fn meldor_nurbs_patch(
    points: *const [f32; 4], ku: *const f32, kv: *const f32,
    nu: i32, nv: i32, ou: i32, ov: i32, cyclic: i32,
    rows: i32, cols: i32, out: *mut [f32; 3],
) -> i32 {
    if points.is_null() || ku.is_null() || kv.is_null() || out.is_null() ||
       nu < 2 || nv < 2 || nu > 999 || nv > 999 || ou < 2 || ov < 2 ||
       ou > 6 || ov > 6 || rows < nu || cols < nv || rows as i64 * cols as i64 > 16_000_000 {
        return 0;
    }
    let closed = [cyclic & 1 != 0, cyclic & 2 != 0];
    let knots = |n, o, c| (n + o + if c { o - 1 } else { 0 }) as usize;
    nurbs_patch::sample(
        std::slice::from_raw_parts(points, (nu * nv) as usize),
        [std::slice::from_raw_parts(ku, knots(nu, ou, closed[0])),
         std::slice::from_raw_parts(kv, knots(nv, ov, closed[1]))],
        [nu as usize, nv as usize], [ou as usize, ov as usize], closed,
        [rows as usize, cols as usize], std::slice::from_raw_parts_mut(out, (rows * cols) as usize),
    ) as i32
}

mod uv_arrange;

// SAFETY: the editor passes separate contiguous buffers with three entries per
// triangle, and a two-float placement point. Only the temporary UVs are writable.
#[no_mangle]
pub unsafe extern "C" fn meldor_uv_arrange_triangles(
    vertices: *const i32, uv: *mut [f32; 2], face_count: i32,
    axis: i32, align: i32, order: i32, margin: f32, position: *const f32,
) -> bool {
    use uv_arrange as ua;
    if vertices.is_null() || uv.is_null() || position.is_null() ||
       !(1..=65536).contains(&face_count) {
        return false;
    }
    let n = face_count as usize;
    let vertices = std::slice::from_raw_parts(vertices, n * 3);
    let uv = std::slice::from_raw_parts_mut(uv, n * 3);
    let mut faces = Vec::with_capacity(n);
    let mut coords = Vec::with_capacity(n);
    let mut chosen = Vec::with_capacity(n);
    for (f, t) in vertices.chunks_exact(3).zip(uv.chunks_exact(3)) {
        if f.iter().any(|&v| v < 0) || f[0] == f[1] || f[1] == f[2] || f[2] == f[0] {
            return false;
        }
        faces.push(vec![f[0] as usize, f[1] as usize, f[2] as usize]);
        coords.push(t.to_vec());
        chosen.push(vec![true; 3]);
    }
    let how = ua::How {
        start: ua::START_POINT, point: [*position, *position.add(1)],
        axis: axis as usize, align: align as usize, order: order as usize, margin,
    };
    let sheet = ua::Sheet {faces: &faces, uvs: &coords, chosen: &chosen, sides: &Vec::new()};
    let result = ua::arrange(&vec![sheet], &how);
    if result.status != ua::STATUS_DONE || result.islands == 0 ||
       result.uvs.len() != 1 || result.uvs[0].len() != n ||
       result.uvs[0].iter().any(|row| row.len() != 3 || row.iter().flatten().any(|x| !x.is_finite())) {
        return false;
    }
    for (dest, row) in uv.chunks_exact_mut(3).zip(&result.uvs[0]) {
        dest.copy_from_slice(row);
    }
    true
}

mod uv_edge_faces;
mod uv_edge_dot;
mod uv_face_geometry;
mod curved_indexed;
mod indexed_planar;
mod uv_bounds;
mod fused_planar;
mod mesh_support_uv;
mod normal_image_uv;
mod parts_uv_read;

// Wire conversion only. UV calculations live in the Rattle sources.
fn uv_reply(command: &str, mut data: &[u8]) -> Option<String> {
    const MAX_CORNERS: usize = 4_194_304;
    fn take<const N: usize>(s: &mut &[u8]) -> Option<[u8; N]> {
        let value = s.get(..N)?.try_into().ok()?;
        *s = &s[N..];
        Some(value)
    }
    fn point(s: &mut &[u8]) -> Option<[f64; 3]> {
        let mut value = [0.0; 3];
        for x in &mut value {
            *x = f32::from_le_bytes(take(s)?) as f64;
        }
        Some(value)
    }
    fn append(out: &mut String, value: f32) {
        const DIGIT: &[u8] = b"0123456789abcdef";
        for byte in value.to_le_bytes() {
            out.push(DIGIT[(byte >> 4) as usize] as char);
            out.push(DIGIT[(byte & 15) as usize] as char);
        }
    }
    let mut out = String::new();
    match command {
        "uv_edge_faces 1" | "uv_edge_faces 2" | "uv_edge_geometry 1" => {
            let with_normals = command == "uv_edge_faces 2";
            let ne = u32::from_le_bytes(take(&mut data)?) as usize;
            let nf = u32::from_le_bytes(take(&mut data)?) as usize;
            let nc = u32::from_le_bytes(take(&mut data)?) as usize;
            let geometry = command == "uv_edge_geometry 1";
            let nv = if geometry { u32::from_le_bytes(take(&mut data)?) as usize } else { 0 };
            if ne > MAX_CORNERS || nv > MAX_CORNERS || nc > MAX_CORNERS || nf > nc / 3 {
                return None;
            }
            let extra = if geometry { 12 * nv + 4 * nc + ne }
                        else if with_normals { 12 * nf + ne } else { 0 };
            if data.len() != 4 * (nf + 1 + nc) + nf + extra
            {
                return None;
            }
            let mut starts = Vec::with_capacity(nf + 1);
            let mut edges = Vec::with_capacity(nc);
            for _ in 0..=nf {
                starts.push(u32::from_le_bytes(take(&mut data)?));
            }
            for _ in 0..nc {
                edges.push(u32::from_le_bytes(take(&mut data)?));
            }
            let mask = if geometry {
                let (smooth, mut rest) = data.split_at(nf);
                let mut xyz = Vec::with_capacity(3 * nv);
                let mut corners = Vec::with_capacity(nc);
                for _ in 0..3 * nv {
                    xyz.push(f32::from_le_bytes(take(&mut rest)?));
                }
                for _ in 0..nc {
                    corners.push(u32::from_le_bytes(take(&mut rest)?));
                }
                let normals = uv_face_geometry::normals(&xyz, &starts, &corners)?;
                uv_edge_dot::sharp(ne, &starts, &edges, smooth, &normals, rest)?
            } else if with_normals {
                let (smooth, rest) = data.split_at(nf);
                let (vectors, previous) = rest.split_at(12 * nf);
                let normals: Vec<f32> = vectors.chunks_exact(4)
                    .map(|v| f32::from_le_bytes([v[0], v[1], v[2], v[3]]))
                    .collect();
                uv_edge_dot::sharp(ne, &starts, &edges, smooth, &normals, previous)?
            } else {
                uv_edge_faces::angle_candidates(ne, &starts, &edges, data)?
            };
            out.reserve(mask.len());
            for bit in mask {
                out.push(if bit == 1 { '1' } else { '0' });
            }
        }
        "uv_curved_indexed 1" | "uv_curved_indexed 2" => {
            let kind = u32::from_le_bytes(take(&mut data)?);
            let nv = u32::from_le_bytes(take(&mut data)?) as usize;
            let nf = u32::from_le_bytes(take(&mut data)?) as usize;
            let nc = u32::from_le_bytes(take(&mut data)?) as usize;
            let auto = command == "uv_curved_indexed 2";
            if kind > 3 || nv == 0 || nv > MAX_CORNERS || nf == 0 || nf > nc / 3
                || nc > MAX_CORNERS {
                return None;
            }
            let repeats = if auto { None } else { Some(f64::from_le_bytes(take(&mut data)?)) };
            let extra = if auto { 12 * nf } else { 8 * (nv + nf) };
            if data.len() != 12 * nv + 4 * (nf + 1 + nc) + extra {
                return None;
            }
            let mut xyz = Vec::with_capacity(3 * nv);
            let mut starts = Vec::with_capacity(nf + 1);
            let mut corners = Vec::with_capacity(nc);
            let mut angles = Vec::with_capacity(nv);
            let mut centers = Vec::with_capacity(nf);
            for _ in 0..3 * nv { xyz.push(f32::from_le_bytes(take(&mut data)?)); }
            for _ in 0..=nf { starts.push(u32::from_le_bytes(take(&mut data)?)); }
            for _ in 0..nc { corners.push(u32::from_le_bytes(take(&mut data)?)); }
            let values = if let Some(scale) = repeats {
                for _ in 0..nv { angles.push(f64::from_le_bytes(take(&mut data)?)); }
                for _ in 0..nf { centers.push(f64::from_le_bytes(take(&mut data)?)); }
                curved_indexed::project(kind, &xyz, &starts, &corners, &angles, &centers, scale)?
            } else {
                // Match math.atan2, including signed zero at the seam. Use the
                // original Blender centers; polygon averaging order matters.
                for p in xyz.chunks_exact(3) {
                    angles.push(f64::from(p[1]).atan2(f64::from(p[0])));
                }
                for _ in 0..nf {
                    let [x, y, z] = point(&mut data)?;
                    if !x.is_finite() || !y.is_finite() || !z.is_finite() {
                        return None;
                    }
                    centers.push(y.atan2(x));
                }
                let uv = curved_indexed::project_auto(kind, &xyz, &starts, &corners, &angles, &centers)?;
                if uv.is_empty() {
                    return Some("zero_extent".to_owned());
                }
                uv
            };
            out.reserve(16 * nc);
            for value in values { append(&mut out, value); }
        }
        "uv_indexed 1" | "uv_indexed 2" => {
            let bounds = if command == "uv_indexed 1" {
                let mut low = [0.0; 3];
                let mut size = [0.0; 3];
                for x in low.iter_mut().chain(size.iter_mut()) {
                    *x = f64::from_le_bytes(take(&mut data)?);
                }
                Some((low, size))
            } else {
                None
            };
            let nv = u32::from_le_bytes(take(&mut data)?) as usize;
            let nf = u32::from_le_bytes(take(&mut data)?) as usize;
            let nc = u32::from_le_bytes(take(&mut data)?) as usize;
            if !(1..=MAX_CORNERS).contains(&nv) || !(1..=MAX_CORNERS).contains(&nf)
                || !(3..=MAX_CORNERS).contains(&nc) || nf > nc / 3
                || data.len() != 12 * nv + 16 * nf + 4 + 4 * nc
            {
                return None;
            }
            let mut xyz = Vec::with_capacity(3 * nv);
            let mut normals = Vec::with_capacity(3 * nf);
            let mut starts = Vec::with_capacity(nf + 1);
            let mut corners = Vec::with_capacity(nc);
            for _ in 0..3 * nv {
                xyz.push(f32::from_le_bytes(take(&mut data)?));
            }
            for _ in 0..3 * nf {
                normals.push(f32::from_le_bytes(take(&mut data)?));
            }
            for _ in 0..=nf {
                starts.push(u32::from_le_bytes(take(&mut data)?));
            }
            for _ in 0..nc {
                corners.push(u32::from_le_bytes(take(&mut data)?));
            }
            let pairs = match bounds {
                Some((low, size)) => indexed_planar::project(&xyz, &normals, &starts, &corners, low, size)?,
                None => fused_planar::project(&xyz, &normals, &starts, &corners)?,
            };
            out.reserve(nc * 16);
            for [u, v] in pairs {
                append(&mut out, u);
                append(&mut out, v);
            }
        }
        "uv_offset 1" => {
            let du = f64::from_le_bytes(take(&mut data)?);
            let dv = f64::from_le_bytes(take(&mut data)?);
            if data.len() % 8 != 0 || data.len() / 8 > MAX_CORNERS {
                return None;
            }
            let mut values = Vec::with_capacity(data.len() / 4);
            while !data.is_empty() {
                values.push(f32::from_le_bytes(take(&mut data)?));
            }
            if !parts_uv_read::offset_uv(&mut values, du, dv) {
                return None;
            }
            out.reserve(values.len() * 8);
            for v in values {
                append(&mut out, v);
            }
        }
        "uv_triangles 1" => {
            let count = u32::from_le_bytes(take(&mut data)?) as usize;
            if count > MAX_CORNERS || data.len() < count * 8 {
                return None;
            }
            let n = data.len() - count * 8;
            if n % 12 != 0 || n / 4 > MAX_CORNERS {
                return None;
            }
            let mut uv = Vec::with_capacity(count * 2);
            for _ in 0..count * 2 {
                uv.push(f32::from_le_bytes(take(&mut data)?) as f64);
            }
            let mut triangles = Vec::with_capacity(n / 12);
            while !data.is_empty() {
                let mut loops = [0; 3];
                for i in &mut loops {
                    *i = u32::from_le_bytes(take(&mut data)?) as usize;
                }
                triangles.push(loops);
            }
            out.reserve(triangles.len() * 48);
            for tri in normal_image_uv::corners_by_triangle(&uv, &triangles)? {
                for pair in tri {
                    append(&mut out, pair[0] as f32);
                    append(&mut out, pair[1] as f32);
                }
            }
        }
        "uv_planar 1" => {
            let mut low = [0.0; 3];
            let mut size = [0.0; 3];
            for x in low.iter_mut().chain(size.iter_mut()) {
                *x = f64::from_le_bytes(take(&mut data)?);
            }
            let mut total = 0;
            let mut corners = Vec::new();
            while !data.is_empty() {
                let normal = point(&mut data)?;
                let count = u32::from_le_bytes(take(&mut data)?) as usize;
                if count < 3 || count > MAX_CORNERS - total || count > data.len() / 12 {
                    return None;
                }
                total += count;
                corners.clear();
                for _ in 0..count {
                    corners.push(point(&mut data)?);
                }
                for pair in mesh_support_uv::project_planar_uv(&corners, normal, low, size).ok()? {
                    append(&mut out, pair[0] as f32);
                    append(&mut out, pair[1] as f32);
                }
            }
        }
        _ => return None,
    }
    Some(out)
}


// SPDX-License-Identifier: GPL-3.0-or-later
mod uv_align_reduce;

/// # Safety
/// The caller exclusively owns seven initialized doubles and supplies count readable
/// pairs of UVs for this call. The two buffers must be disjoint.
#[no_mangle]
pub unsafe extern "C" fn meldor_uv_align_reduce(
    state: *mut f64, points: *const [f32; 2], count: i32,
) -> bool {
    if state.is_null() || points.is_null() || !state.is_aligned() || !points.is_aligned()
        || !(1..=1024).contains(&count)
    {
        return false;
    }
    let mut local = unsafe { state.cast::<[f64; 7]>().read() };
    let batch = unsafe { std::slice::from_raw_parts(points, count as usize) };
    if !uv_align_reduce::reduce(&mut local, batch) {
        return false;
    }
    unsafe { state.cast::<[f64; 7]>().write(local) };
    true
}

/// # Safety
/// The caller supplies seven initialized doubles and a separate writable pair of floats.
/// Return 0 for weld, 1 or 2 for the resolved axis, or -1 without touching the result.
#[no_mangle]
pub unsafe extern "C" fn meldor_uv_align_finish(
    state: *const f64, mode: i32, result: *mut f32,
) -> i32 {
    if state.is_null() || result.is_null() || !state.is_aligned() || !result.is_aligned() {
        return -1;
    }
    let local = unsafe { state.cast::<[f64; 7]>().read() };
    match uv_align_reduce::finish(&local, mode as u32) {
        Some((axis, pos)) => {
            unsafe { result.cast::<[f32; 2]>().write(pos) };
            axis as i32
        }
        None => -1,
    }
}

// SPDX-License-Identifier: GPL-3.0-or-later
mod scale183_uniform;

/// # Safety
/// 呼び出し元は初期化済みの float3 を count 個、呼び出し中は排他的に渡す。
/// 元のメッシュには書き込まず、全区間が成功したときだけ作業配列を採用する。
#[no_mangle]
pub unsafe extern "C" fn meldor_scale_uniform_183(
    points: *mut [f32; 3],
    count: i32,
    cx: f32,
    cy: f32,
    cz: f32,
    factor: f32,
) -> bool {
    if points.is_null()
        || !points.is_aligned()
        || count <= 0
        || count as usize > isize::MAX as usize / std::mem::size_of::<[f32; 3]>()
    {
        return false;
    }
    let work = unsafe { std::slice::from_raw_parts_mut(points, count as usize) };
    scale183_uniform::uniform(work, [cx, cy, cz], factor)
}

// SPDX-License-Identifier: GPL-3.0-or-later
mod uv36_reduce;

/// # Safety
/// state は初期化済みの倍精度数七つを排他的に渡す。points は別領域にある
/// 読み取り可能な UV 座標 count 組。一つの操作内では最後まで同じ mode を使う。
#[no_mangle]
pub unsafe extern "C" fn meldor_uv_align_reduce_mode(
    state: *mut f64,
    points: *const [f32; 2],
    count: i32,
    mode: i32,
) -> bool {
    if state.is_null()
        || points.is_null()
        || !state.is_aligned()
        || !points.is_aligned()
        || !(1..=1024).contains(&count)
        || !(0..=3).contains(&mode)
    {
        return false;
    }
    let state = unsafe { &mut *state.cast::<[f64; 7]>() };
    let batch = unsafe { std::slice::from_raw_parts(points, count as usize) };
    uv36_reduce::reduce(state, batch, mode as u32)
}

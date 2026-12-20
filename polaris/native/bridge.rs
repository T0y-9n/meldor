// SPDX-License-Identifier: GPL-3.0-or-later
// ABI and precision conversion only. Rattle owns the Boolean and provenance.
#![allow(dead_code)]
mod boolean;
mod boolean_cdt;
mod boolean_check;
mod boolean_classify;
mod boolean_cut;
mod loft_exact;
mod numeric;
mod panel;
mod stack;

use std::{panic, ptr, slice};
use boolean::{Mesh, NONE, STATUS_DONE};

#[repr(C)]
pub struct Input {
    positions: *const [f32; 3],
    offsets: *const i32,
    corners: *const i32,
    vert_starts: *const i32,
    face_starts: *const i32,
    nv: usize, nf: usize, nc: usize, count: usize, operation: usize,
}

#[repr(C)]
pub struct View {
    positions: *const [f32; 3],
    offsets: *const i32,
    corners: *const i32,
    vert_orig: *const i32,
    face_orig: *const i32,
    nv: usize, nf: usize, nc: usize,
}

pub struct Owned {
    positions: Vec<[f32; 3]>,
    offsets: Vec<i32>,
    corners: Vec<i32>,
    vert_orig: Vec<i32>,
    face_orig: Vec<i32>,
}

impl Owned {
    fn view(&self) -> View {
        View {
            positions: self.positions.as_ptr(), offsets: self.offsets.as_ptr(),
            corners: self.corners.as_ptr(), vert_orig: self.vert_orig.as_ptr(),
            face_orig: self.face_orig.as_ptr(), nv: self.positions.len(),
            nf: self.face_orig.len(), nc: self.corners.len(),
        }
    }
}

fn operand(positions: &[[f32; 3]], offsets: &[i32], corners: &[i32], base: usize) -> Option<Mesh> {
    let mut mesh = boolean::empty_mesh();
    for p in positions {
        mesh.positions.push(p.map(f64::from));
    }
    for pair in offsets.windows(2) {
        let face = corners.get(pair[0] as usize..pair[1] as usize)?;
        if !(3..=256).contains(&face.len()) {
            return None;
        }
        for &v in face {
            let index = (v as usize).checked_sub(base)?;
            if index >= positions.len() {
                return None;
            }
            mesh.corners.push(index);
        }
        mesh.face_starts.push(mesh.corners.len());
    }
    Some(mesh)
}

fn solve(positions: &[[f32; 3]], offsets: &[i32], corners: &[i32],
         vertices: &[i32], faces: &[i32], op: usize) -> Option<Owned> {
    if op > 2 || vertices.len() < 3 || vertices.len() != faces.len()
        || vertices[0] != 0 || faces[0] != 0 || offsets.first() != Some(&0)
        || *offsets.last()? as usize != corners.len()
        || *vertices.last()? as usize != positions.len()
        || (*faces.last()? as usize).checked_add(1)? != offsets.len() {
        return None;
    }
    let read = |i: usize| {
        let v = vertices[i] as usize;
        let f = faces[i] as usize;
        let xyz = positions.get(v..vertices[i + 1] as usize)?;
        let polys = offsets.get(f..=faces[i + 1] as usize)?;
        if xyz.len() < 4 || polys.len() < 5 { return None; }
        Some(stack::original(operand(xyz, polys, corners, v)?, v, f))
    };
    let mut a = read(0)?;
    for i in 1..vertices.len() - 1 {
        let b = read(i)?;
        let mut result = stack::step(&a, &b, op);
        if result.status != STATUS_DONE || result.openings != 0
            || result.mesh.positions.len() > boolean::MAX_ELEMENTS
            || result.face_origin.len() > boolean::MAX_ELEMENTS
            || result.mesh.corners.len() > 8 * boolean::MAX_ELEMENTS {
            return None;
        }
        // Keep the intermediate cuts in double precision. On the last pass,
        // verify the actual single-precision coordinates Blender will store.
        if i + 2 == vertices.len() {
            let mut changed = false;
            for point in &mut result.mesh.positions {
                let stored = point.map(|v| f64::from(v as f32));
                changed |= *point != stored;
                *point = stored;
            }
            if changed {
                let m = &result.mesh;
                let v = boolean_check::volume(&m.positions, &m.face_starts, &m.corners);
                if !v.is_finite() || v <= 0.0 || (v - result.volume[2]).abs()
                    > 2e-5 * result.volume[2].abs() + 1e-24 {
                    return None;
                }
                result.volume[2] = v;
                if boolean_check::verify(&a.mesh, &b.mesh, &result, &boolean::settings(op))[0]
                    != boolean::ERROR_NONE {
                    return None;
                }
            }
        }
        a = stack::trace(&a, &b, result);
        if stack::finished(&a, op) { break; }
    }
    // Attribute lookup compares each result corner against the edges of its
    // original polygon. Fall back before handing Blender an excessive scan.
    let mut comparisons = 0usize;
    for (&parent, f) in a.faces.iter().zip(a.mesh.face_starts.windows(2)) {
        let source = offsets.get(parent..=parent.checked_add(1)?)?;
        comparisons += (source[1] - source[0]) as usize * (f[1] - f[0]);
        if comparisons > boolean::MAX_TESTS { return None; }
    }
    let indices = |raw: Vec<usize>| raw.into_iter().map(|i| if i == NONE { -1 } else { i as i32 }).collect();
    Some(Owned {
        positions: a.mesh.positions.into_iter().map(|p| p.map(|v| v as f32)).collect(),
        offsets: indices(a.mesh.face_starts), corners: indices(a.mesh.corners),
        vert_orig: indices(a.vertices), face_orig: indices(a.faces),
    })
}

/// # Safety
/// Input spans belong to Blender and cover nv, nf+1, nc, count+1 and count+1
/// items, respectively. The returned read-only spans live until release.
#[no_mangle]
pub unsafe extern "C" fn polaris_boolean(input: *const Input, output: *mut View) -> *mut Owned {
    let Some(x) = input.as_ref() else { return ptr::null_mut(); };
    if output.is_null() || x.positions.is_null() || x.offsets.is_null() || x.corners.is_null()
        || x.vert_starts.is_null() || x.face_starts.is_null() || !(2..=128).contains(&x.count)
        || x.nv > 32768 || x.nf > 32768 || x.nc > 131072 || x.operation > 2 {
        return ptr::null_mut();
    }
    let result = panic::catch_unwind(|| solve(
        slice::from_raw_parts(x.positions, x.nv), slice::from_raw_parts(x.offsets, x.nf + 1),
        slice::from_raw_parts(x.corners, x.nc), slice::from_raw_parts(x.vert_starts, x.count + 1),
        slice::from_raw_parts(x.face_starts, x.count + 1), x.operation,
    ));
    if let Ok(Some(data)) = result {
        let owner = Box::new(data);
        output.write(owner.view());
        Box::into_raw(owner)
    } else {
        ptr::null_mut()
    }
}

/// # Safety
/// Pass the unmodified owner returned by polaris_boolean exactly once.
#[no_mangle]
pub unsafe extern "C" fn polaris_boolean_release(owner: *mut Owned) {
    if !owner.is_null() { drop(Box::from_raw(owner)); }
}

/// # Safety
/// triangles contains count contiguous arrays of nine doubles, workpiece first.
/// The caller owns space for all seven result values. Neither span is retained.
#[no_mangle]
pub unsafe extern "C" fn polaris_panel_plan(
    triangles: *const [f64; 9], count: usize, host_count: usize,
    width: f64, height: f64, requested: f64, keep: f64, through: i32,
    tolerance: f64, out: *mut [f64; 7],
) -> i32 {
    if triangles.is_null() || out.is_null() || !(1..=500000).contains(&count) {
        return panel::INVALID as i32;
    }
    match panic::catch_unwind(|| panel::measure(
        slice::from_raw_parts(triangles, count), host_count, width, height, requested,
        keep, through != 0, tolerance,
    )) {
        Ok(plan) => {
            out.write(plan.values);
            plan.code as i32
        }
        Err(_) => panel::INVALID as i32,
    }
}

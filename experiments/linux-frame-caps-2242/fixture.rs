// SPDX-License-Identifier: GPL-3.0-or-later
//! Run the selected F10 scalar, INI parser, and frame-clock code without a title.
#![allow(dead_code)]
extern crate self as larp_core;
extern crate self as larp_game;
extern crate self as larp_gpu;
extern crate self as tracing;

use std::path::{Path, PathBuf};
use std::sync::{Mutex, atomic::AtomicBool};

use settings::{BLOCK_SIZE, Kind, SETTINGS, Setting, Target, When, size, size_of};

#[path = "game-settings.rs"]
mod settings;
#[path = "config-file.rs"]
mod file;
#[path = "clock.rs"]
mod frame;

#[macro_export]
macro_rules! warn { ($($tokens:tt)*) => {{}} }
#[macro_export]
macro_rules! info { ($($tokens:tt)*) => {{}} }

mod i18n {
    pub fn text(key: &str) -> &str {
        match key {
            "menu.value.title" => "title",
            "menu.value.default" => "default",
            _ => key,
        }
    }
    pub fn format(key: &str, _: &[&str]) -> String { key.to_owned() }
    pub fn language_tag(_: &str) -> Option<&'static str> { None }
    pub fn language_name(_: &str) -> Option<&'static str> { None }
}
mod hud_layout {
    pub fn virtual_hud() -> bool { false }
    pub fn live() -> bool { false }
    pub fn active_virtual_size() -> Option<(u32,u32)> { None }
}
mod dlss { pub fn live() -> bool { false } }

const LAYER_KEYS: &[&str] = &[];
const LOD_KEY: &str = "object_detail_distance";
static STATE: Mutex<Option<State>> = Mutex::new(None);
static QUEUED: AtomicBool = AtomicBool::new(false);

struct State {
    path: PathBuf,
    file: file::File,
    opts: Vec<Opt>,
    applied: bool,
    live: bool,
}

fn state() -> std::sync::MutexGuard<'static, Option<State>> { STATE.lock().unwrap() }
fn ours(target: Target, _: Option<f64>) { assert!(matches!(target, Target::Field { .. })); }
fn lod_want(_: Option<f64>) { unreachable!() }
fn legacy_ui_size(_: Option<(u32,u32)>) -> (u32,u32) { unreachable!() }

include!("cap-source.rs");
include!("load-body.rs");
mod menu {
    use super::*;
    include!("change.rs");
}

fn deliver_to_fake_manager(block: &mut [u8; BLOCK_SIZE]) {
    let mut guard = state();
    let s = guard.as_mut().unwrap();
    let block = block.as_mut_ptr();
    let labels = include!("handover-body.rs");
    assert_eq!(labels.len(), 1);
}

fn apply(block: &mut [u8; BLOCK_SIZE]) {
    // SAFETY: The synthetic array is full-sized and only this call accesses it.
    unsafe { applying(block.as_mut_ptr()) };
}

fn install(path: &Path) {
    *state() = Some(load_frame_rate(path.to_owned(), std::fs::read_to_string(path).unwrap()));
}

fn main() {
    let mut args = std::env::args_os().skip(1);
    let phase = args.next().unwrap();
    let path = PathBuf::from(args.next().unwrap());
    frame::init_clock();
    install(&path);

    let mut block = [0; BLOCK_SIZE];
    block[0x660..0x664].copy_from_slice(&30u32.to_le_bytes());
    apply(&mut block);
    if phase == "edit" {
        let text = args.next().unwrap();
        let text = text.to_str().unwrap();
        {
            let mut guard = state();
            let s = guard.as_mut().unwrap();
            assert!(s.opts[0].env.is_none());
            let index = parse(s.opts[0].def, text).unwrap();
            menu::change(s, 0, index);
        }
        deliver_to_fake_manager(&mut block);
        apply(&mut block);
    } else {
        assert_eq!(phase, "reload");
    }
    let guard = state();
    let opt = &guard.as_ref().unwrap().opts[0];
    let saved = opt.running.map_or("default", |i| opt.def.choices[i].text);
    let shown = opt.env.as_ref().map_or_else(|| opt.display_text(opt.wanted), |(t, _)| t.clone());
    let cap = u32::from_le_bytes(block[0x660..0x664].try_into().unwrap());
    println!("audit\t{saved}\t{shown}\t{}\t{cap}\t{}", opt.env.is_some(), frame::interval_ns());
}

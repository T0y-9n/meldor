# Meldor 0.27.6

Meldor is a Blender 5.3.1 fork for modeling game assets. Build a part from a script, check how it fits, and edit the mesh in the 3D Viewport.

[**Download for Windows x64**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.27.6)  
[User guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.6/meldor/GUIDE.en.md) · [Scripting examples](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.6/meldor/AI.en.md)

## What's new in 0.27.6

When you smooth several vertex groups or repeat the operation in Edit Mode, Meldor now finds the visible neighbors of each vertex once and reuses that list for the rest of the operation.

The faster path runs when at least 64 vertices take part and the number of passes multiplied by the number of unlocked target groups is at least four. For example, you can smooth one group four times or four groups once. No new setting is needed.

The Windows build compiles Meldor’s Rattle geometry modules in Rust compatibility mode.

---

## 日本語

MeldorはBlender 5.3.1を基にしたゲーム素材向けの3D造形ソフトです。台本から部品を作り、組み合わせたときの収まりを調べ、3Dビューで形を調整できます。

[**Windows x64 版のダウンロード**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.27.6)  
[使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.6/meldor/GUIDE.ja.md) · [スクリプトの使用例](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.6/meldor/AI.ja.md)

### 0.27.6 の変更点

編集モードで複数の頂点グループのウェイトを滑らかにするときや、処理を繰り返すときに、隣り合う表示中の頂点を一度だけ調べ、その操作が終わるまで一覧を再利用します。

対象の頂点が64個以上あり、反復回数とロックされていない対象グループ数の積が4以上の場合に自動で切り替わります。例えば、1グループを4回、または4グループを1回処理するときに有効です。設定を変える必要はありません。

WindowsではRattleの形状計算モジュールをRust互換モードでビルドします。

---

<!--
Keep this document short & concise,
linking to external resources instead of including content in-line.
See 'release/text/readme.html' for the end user read-me.
-->

> [!IMPORTANT]
> Cloning from this [GitHub mirror](https://github.com/blender/blender) may cause Git LFS errors. To avoid this, use `GIT_LFS_SKIP_SMUDGE=1` when doing your initial clone.  
> See [the documentation](https://developer.blender.org/docs/handbook/contributing/using_git/clone_update/#github-mirror) for full instructions.

Blender
=======

Blender is the free and open source 3D creation suite.
It supports the entirety of the 3D pipeline—modeling, rigging, animation, simulation, rendering, compositing,
motion tracking and video editing.

![Blender screenshot](https://code.blender.org/wp-content/uploads/2018/12/springrg.jpg "Blender screenshot")

Project Pages
-------------

- [Main Website](http://www.blender.org)
- [Reference Manual](https://docs.blender.org/manual/en/latest/index.html)
- [User Community](https://www.blender.org/community/)

Development
-----------

- [Build Instructions](https://developer.blender.org/docs/handbook/building_blender/)
- [Code Review & Bug Tracker](https://projects.blender.org)
- [Developer Forum](https://devtalk.blender.org)
- [Developer Documentation](https://developer.blender.org/docs/)


License
-------

Blender as a whole is licensed under the GNU General Public License, Version 3.
Individual files may have a different but compatible license.

See [blender.org/about/license](https://www.blender.org/about/license) for details.

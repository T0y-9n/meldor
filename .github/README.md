# Meldor 0.28.6

Meldor is a Blender 5.3.1 fork for modeling game assets. Build a part from a script, check how it fits, and edit the mesh in the 3D Viewport.

[**Download for Windows x64**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.28.6)  
[User guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.6/meldor/GUIDE.en.md) · [Scripting examples](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.6/meldor/AI.en.md)

## What's new in 0.28.6

In Armature Edit Mode, select the child bones, then select the parent last. Press **Ctrl+P → Connected** to move the head of each child to the tip of the parent. Choose **Keep Offset** instead if the bones should stay in place.

Connecting many bones in a long chain now takes less time. Meldor uses a Rattle routine to track which descendants move with each bone. It keeps the order of the individual moves so rounding stays consistent. X-Axis Mirror and Keep Offset use the same code as before.

The Windows build compiles Meldor’s Rattle geometry modules in Rust compatibility mode.

---

## 日本語

MeldorはBlender 5.3.1を基にしたゲーム素材向けの3D造形ソフトです。台本から部品を作り、組み合わせたときの収まりを調べ、3Dビューで形を調整できます。

[**Windows x64 版のダウンロード**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.28.6)  
[使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.6/meldor/GUIDE.ja.md) · [スクリプトの使用例](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.6/meldor/AI.ja.md)

### 0.28.6 の変更点

アーマチュアの編集モードで子にしたい骨を選び、最後に親にする骨を選びます。**Ctrl+P → 接続**で、子の骨の根元が親の先端に移動します。位置を変えずに親子関係を設定するには「オフセットを保持」を選びます。

長い鎖状の骨をまとめて接続する処理を高速化しました。各骨と一緒に動く子孫の骨をRattleで追跡します。丸め方が変わらないように、移動を加える順番を保っています。X軸ミラーと「オフセットを保持」の処理は従来どおりです。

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

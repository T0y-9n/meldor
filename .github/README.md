# Meldor 0.27.4

Meldor is a Blender 5.3.1 fork for modeling game assets. Build a part from a script, check how it fits, and edit the mesh in the 3D Viewport.

[**Download for Windows x64**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.27.4)  
[User guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.4/meldor/GUIDE.en.md) · [Scripting examples](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.4/meldor/AI.en.md)

## What's new in 0.27.4

Meldor now fetches the topology map once per mirror operation. It swaps entire weight lists between paired vertices, keeping the groups in their original order.

In Object Mode, run **Mirror Vertex Group** with **Mirror Weights**, **All Groups** and **Topology Mirror** on. Leave **Flip Group Names** and both selection masks off. This change applies to meshes with at least 64 vertices. Other settings keep the existing behavior.

The Windows build compiles Meldor’s Rattle geometry modules in Rust compatibility mode.

---

## 日本語

MeldorはBlender 5.3.1を基にしたゲーム素材向けの3D造形ソフトです。台本から部品を作り、組み合わせたときの収まりを調べ、3Dビューで形を調整できます。

[**Windows x64 版のダウンロード**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.27.4)  
[使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.4/meldor/GUIDE.ja.md) · [スクリプトの使用例](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.4/meldor/AI.ja.md)

### 0.27.4 の変更点

メッシュの左右でウェイトを入れ替えるとき、頂点のつながりから作った対応表を操作ごとに一度だけ取得し、左右の頂点のウェイトを一覧ごと交換します。各頂点がグループに入った順番も保ちます。

オブジェクトモードの「頂点グループをミラー」で、ウェイトの反転、全グループ、トポロジーミラーをオンにします。グループ名の反転と、面・頂点の選択マスクはオフにしてください。対象は64頂点以上のメッシュです。それ以外の設定では従来の処理を使います。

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

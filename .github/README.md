# Meldor 0.27.2

Meldor is a Blender 5.3.1 fork for modeling game assets. Build a part from a script, check how it fits, and edit the mesh in the 3D Viewport.

[**Download for Windows x64**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.27.2)  
[User guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.2/meldor/GUIDE.en.md) · [Scripting examples](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.2/meldor/AI.en.md)

## What's new in 0.27.2

In Geometry Nodes, **Merge by Distance → All** now searches nearby grid cells for vertices to merge. This can speed up cleanup on large meshes, especially when many vertices share the same position.

The node keeps the existing search for small meshes, sparse selections and widely separated vertices. Connected mode, point clouds and the Edit Mode tool are unchanged.

The Windows build compiles Meldor’s Rattle geometry modules in Rust compatibility mode.

---

## 日本語

MeldorはBlender 5.3.1を基にしたゲーム素材向けの3D造形ソフトです。台本から部品を作り、組み合わせたときの収まりを調べ、3Dビューで形を調整できます。

[**Windows x64 版のダウンロード**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.27.2)  
[使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.2/meldor/GUIDE.ja.md) · [スクリプトの使用例](https://github.com/T0y-9n/meldor/blob/meldor-v0.27.2/meldor/AI.ja.md)

### 0.27.2 の変更点

ジオメトリノードの**「距離でマージ」→「すべて」**で、近くの区画から結合する頂点を探すようになりました。大きなメッシュで、多くの頂点が同じ位置に重なっているときなどに処理時間を短縮できます。

小さなメッシュや選択した頂点の割合が低い場合、頂点同士が極端に離れている場合は従来の方法で探します。接続モード、点群、編集モードのツールは従来どおりです。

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

# Meldor 0.28.0

Meldor is a Blender 5.3.1 fork for modeling game assets. Build a part from a script, check how it fits, and edit the mesh in the 3D Viewport.

[**Download for Windows x64**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.28.0)  
[User guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.0/meldor/GUIDE.en.md) · [Scripting examples](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.0/meldor/AI.en.md)

## What's new in 0.28.0

To put a label on one side of a box, select that face in Edit Mode and choose **Face → Apply Image to Faces**. Pick an image, then use **Fit Each Face** or keep the current layout with **Active UV**. Fit Each Face lets you rotate the image in 90° steps. Meldor packs it into the project when you save.

If several objects share the mesh, choose **Only This Object** to make a separate copy or **All Objects Sharing This Mesh** to update them together.

Edge collapse can now preserve two UV maps. If the two maps lead to different geometry, reduction stops without changing the mesh. For meshes with three or more maps, use a copy with at most two maps before reducing.

The Windows build compiles Meldor’s Rattle geometry modules in Rust compatibility mode.

---

## 日本語

MeldorはBlender 5.3.1を基にしたゲーム素材向けの3D造形ソフトです。台本から部品を作り、組み合わせたときの収まりを調べ、3Dビューで形を調整できます。

[**Windows x64 版のダウンロード**](https://github.com/T0y-9n/meldor/releases/tag/meldor-v0.28.0)  
[使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.0/meldor/GUIDE.ja.md) · [スクリプトの使用例](https://github.com/T0y-9n/meldor/blob/meldor-v0.28.0/meldor/AI.ja.md)

### 0.28.0 の変更点

箱の片側にラベルを貼るには、編集モードでその面を選び、**「面」→「選択面に画像を貼る」** を開きます。画像を指定し、「各面に合わせる」か「現在のUVを使う」を選んでください。「各面に合わせる」では画像を90度ずつ回転できます。画像は保存時に作品に埋め込まれます。

同じメッシュを使う物体が複数ある場合は、「この物体だけ」でメッシュを複製するか、「共有するすべての物体」でまとめて変更できます。

辺を折り畳む減面では、UVマップを2枚まで保持できます。2枚の計算結果で形状が異なる場合、メッシュを変更せずに処理を止めます。3枚以上ある場合は、複製を作り、2枚以下に整理してから減面してください。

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

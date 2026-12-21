# Meldor 0.13.0

[日本語の使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.13.0/meldor/GUIDE.ja.md) · [English guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.13.0/meldor/GUIDE.en.md)

Meldor はゲーム向けの 3D モデルを設計し、寸法を変えながら部品の収まりを確かめるためのソフトです。Blender 5.3.1 から派生し、形状の計算に Rattle を使います。

広い面の端に細い面取りがあると、光の反射が端に引っ張られて見えることがあります。重み付き法線を使うと、頂点の位置や面数を変えずに反射の向きを調整できます。元の隣にコピーを置いて比べられます。

自動減面は、画面上で許せるずれを指定すると複数の候補を六方向から比べます。手動で減面率を探す手間を減らせます。貨物容器の例では、元の380三角形から近景350、中景332、遠景178を採用しました。[条件と不採用の例](https://github.com/T0y-9n/meldor/blob/meldor-v0.13.0/meldor/GUIDE.ja.md#減面率を手で探す手間を減らす)もご覧ください。

Meldor is a 3D modeling application for game assets. Change dimensions, inspect how the parts fit, and keep the result editable. Meldor is based on Blender 5.3.1 and uses Rattle for geometry calculations.

A narrow bevel can bend highlights across a broad panel. Weighted normals let you adjust those highlights while preserving vertex positions and the face count. Place a copy beside the original to compare the two.

Automatic reduction saves you from adjusting the ratio by hand. Set a screen-space tolerance and Meldor compares candidates from six directions. A 380-triangle cargo container retained 350 triangles up close, 332 at medium range and 178 in the distance. See [the settings and a rejected candidate](https://github.com/T0y-9n/meldor/blob/meldor-v0.13.0/meldor/GUIDE.en.md#spend-less-time-tuning-the-reduction-ratio).

Windows x64 向けのソース版です。組み立てた本体でそのまま使えます。  
This is a source release for Windows x64. The tools are built into the application.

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

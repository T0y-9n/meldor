# Meldor 0.12.0

[日本語の使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.12.0/meldor/GUIDE.ja.md) · [English guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.12.0/meldor/GUIDE.en.md)

Meldor はゲーム向けの 3D モデルを設計し、寸法を変えながら部品の収まりを確かめるためのソフトです。Blender 5.3.1 から派生し、形状の計算に Rattle を使います。

リメッシュで元の形を残したまま四角面のコピーを作れます。部品や貫通穴の数、体積の変化を確かめてから採用できます。

面数を減らしたいときは、自動減面で画面上の大きさと許容誤差を指定します。減面率を手で変えながら輪郭や穴を見比べる手間が省けます。貨物容器の例では、元の380三角形から近景350、中景332、遠景178になりました。ガイドに各距離の条件と不採用になった例を載せています。

Meldor is a 3D modeling application for game assets. Change dimensions, inspect how the parts fit, and keep the result editable. Meldor is based on Blender 5.3.1 and uses Rattle for geometry calculations.

Remesh makes an editable quad copy and keeps the original. Check the part count, openings and volume change before using the result.

To reduce the triangle count, use automatic reduction. Set the projected size and error tolerance once and let Meldor try different ratios and check the outlines and openings. A cargo container with 380 triangles retained 350 up close, 332 at medium range and 178 in the distance. The guide shows the settings and why a lighter candidate failed.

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

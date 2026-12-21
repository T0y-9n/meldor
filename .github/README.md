# Meldor 0.9.0

[日本語の使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.9.0/meldor/GUIDE.ja.md) · [English guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.9.0/meldor/GUIDE.en.md)

Meldor はゲーム向けの 3D モデルを設計し、寸法を変えながら部品の収まりを確かめるためのソフトです。Blender 5.3.1 から派生し、形状の計算に Rattle を使います。

前後、左右、上下の六方向や、指定した角度から透過PNGを作れます。部品だけの接写や座標を指定した撮影にも対応し、構図ごとに試し撮りして明るさを調整します。

Meldor is a 3D modeling application for game assets. Change dimensions, inspect how the parts fit, and keep the result editable. Meldor is based on Blender 5.3.1 and uses Rattle for geometry calculations.

Capture transparent PNGs from six sides or a custom angle. Frame a single part or a point in space. Each view gets its own lighting preview and exposure adjustment.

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

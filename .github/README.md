# Meldor 0.22.0

[公式サイトとロードマップ](https://t0y-9n.github.io/meldor/) · [Website and roadmap](https://t0y-9n.github.io/meldor/en/)

[日本語の使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.22.0/meldor/GUIDE.ja.md) · [English guide](https://github.com/T0y-9n/meldor/blob/meldor-v0.22.0/meldor/GUIDE.en.md)

[AI向けの使い方](https://github.com/T0y-9n/meldor/blob/meldor-v0.22.0/meldor/AI.ja.md) · [Guide for AI agents](https://github.com/T0y-9n/meldor/blob/meldor-v0.22.0/meldor/AI.en.md)

Meldor はゲーム向けの 3D モデルを設計し、寸法を変えながら部品の収まりを確かめるためのソフトです。Blender 5.3.1 から派生し、形状の計算に Rattle を使います。

コートをかけた金属や半透明のガラスを、ゲーム用の画像に焼き付けられます。基本の4枚に、材質に応じて最大5枚を加えます。模様にはノイズ、ボロノイ、ガボールなどが使えます。複製を作る前に、画像に残せない設定を調べます。

Blender 5.3.1では、RGBとアルファを別々に使う線形の浮動小数点画像をGLBに出すと、基本色が暗くなる例を確認しました。MeldorではPNGに変換する際にRGBだけをsRGBに変換し、アルファはそのまま保ちます。

自動減面は、画面上で許せるずれを指定すると複数の候補を六方向から比べます。手動で減面率を探す手間を減らせます。貨物容器の例で画面上の基準を満たしたのは、元の380三角形に対して近景350、中景332、遠景178でした。さらに「寸法と中心を保つ」で許容差を1 mmにすると、近景350、中景332、遠景186となりました。個々の取付穴の位置は別に確かめてください。[条件と不採用の例](https://github.com/T0y-9n/meldor/blob/meldor-v0.22.0/meldor/GUIDE.ja.md#減面率を手で探す手間を減らす)もご覧ください。

Meldor is a 3D modeling application for game assets. Change dimensions, inspect how the parts fit, and keep the result editable. Meldor is based on Blender 5.3.1 and uses Rattle for geometry calculations.

Bake coated metal or translucent glass into game textures. Meldor adds up to five maps to the four standard ones as needed. Build patterns with Noise, Voronoi or Gabor textures and check which shader settings a baked copy can preserve.

In Blender 5.3.1 we reproduced a dark base color when exporting a channel-packed linear float image to GLB. When encoding a PNG, Meldor converts the RGB channels to sRGB and preserves alpha independently.

Automatic reduction saves you from adjusting the ratio by hand. Set a screen-space tolerance and Meldor compares candidates from six directions. For a 380-triangle cargo container, the screen-space checks accepted 350 triangles up close, 332 at medium range and 178 in the distance. With Preserve Size and Center set to 1 mm, those counts were 350, 332 and 186. Check the positions of individual mounting holes separately. See [the settings and a rejected candidate](https://github.com/T0y-9n/meldor/blob/meldor-v0.22.0/meldor/GUIDE.en.md#spend-less-time-tuning-the-reduction-ratio).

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

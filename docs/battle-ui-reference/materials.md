# 战场材质

[同一战场的八种主题实测图](materials.webp)

D&D 的 `create_battle` 在 `map` 内接受可选的 `theme`。区域和障碍物可各自传入 `material`。服务端工具枚举、前端默认材质共用 [材质表](../../shared/battle-materials.json)。资源来自 ImageGen 生成的材质图集，运行时由前端按需加载本地 WebP。

| 主题 | 地面 | 墙 | 高差立面 |
| --- | --- | --- | --- |
| cave 洞穴 | stone | rock | rock |
| forest 森林 | forest_grass | hedge | earth |
| wilderness 荒野 | wild_grass | palisade | earth |
| town 城镇 | cobblestone | brick | masonry |
| interior 室内 | wood_floor | timber | timber |
| dungeon 地牢 | dungeon_tile | masonry | masonry |
| ruins 遗迹 | ruin_tile | ruined_wall | ruined_wall |
| snow 雪地 | snow | ice | ice |

还可指定地面 `dirt_road`、`carpet` 和立面 `iron`。门默认木板，地牢门默认铁板，窗使用半透明材质。旧地图根据区域名、场景名、障碍物名称推断主题，无法识别时保留普通石面。无效的外观字段自动忽略。材质不改变通行、遮挡、高度、亮度和困难地形规则。

## 森林小径的 map 示例

```json
{
  "theme": "forest", "width": 4, "height": 4, "illumination": "bright",
  "regions": [
    {"id":"trees","name":"林地","runs":[[0,0,4],[2,0,4],[3,0,4]],"elevation_ft":0},
    {"id":"road","name":"土路","material":"dirt_road","runs":[[1,0,4]],"elevation_ft":0}
  ],
  "transitions": [],
  "obstacles": [
    {"id":"fence","name":"木栅栏","kind":"window","material":"palisade","from":{"x":0,"y":5},"to":{"x":10,"y":5}}
  ]
}
```

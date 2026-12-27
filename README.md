# 烫金照片 Skill

把照片做成会反光的烫金、烫印效果，产出一张静态图和一份会动的版本：iPhone 用实况图，按住能看到反光晃动；安卓用视频。

照片只在你自己的电脑上处理，不会上传。

## 能做什么

| 照片 | 效果 |
|---|---|
| 看得清脸的人像 | 红色涂鸦、蓝色涂鸦、金箔撕边，先出预览，三选一 |
| 背影、风景、建筑、美食、物品、宠物、玩偶 | 把照片里最亮眼的部位变成金属，颜色还是照片原来的，不裁切 |

## 安装

需要 Python 3.9 以上。以 Claude Code 为例，在终端运行：

```bash
git clone https://github.com/ChloeeAnn/xiaoma-foil-photo-card.git ~/.claude/skills/xiaoma-foil-photo-card
python3 -m pip install numpy pillow imageio-ffmpeg
```

用别的 Agent 时，把整个文件夹放进它的 Skill 目录。这个 Agent 必须能看图。

## 使用

把照片发给 Agent，说「把这张照片做成烫金」。它会先问你要 iPhone 实况图还是安卓视频。

iPhone 实况图要在 Mac 上用隔空投送传到手机。

## 使用许可

作者 xiaoma，© 2026 保留所有权利。个人免费使用，**不可商用**，完整条款见 [LICENSE.txt](LICENSE.txt)。

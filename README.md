# 烫印照片 Skill

把照片做成会反光的烫印效果，会产出一张静态图和一份会动的版本：实况live图、视频mp4。

<p><img src="docs/images/red-church.webp" width="100%" alt="红房子，左边原图，右边烫金后"></p>
<p><img src="docs/images/coffee-ribbon.webp" width="100%" alt="蝴蝶结咖啡，左边原图，右边烫金后"></p>
<p><img src="docs/images/temple.webp" width="49%" alt="祈年殿"> <img src="docs/images/lake.webp" width="49%" alt="雪山和湖"></p>
<p><img src="docs/images/dog.webp" width="57.4%" alt="圣诞狗狗"> <img src="docs/images/poster.webp" width="40.6%" alt="《偶然与想象》海报"></p>

照片只在你自己的电脑上处理，不会上传。


## 安装

需要 Python 3.9 以上。以 Claude Code 为例，在终端运行：

```bash
git clone https://github.com/ChloeeAnn/xiaoma-foil-photo-card.git ~/.claude/skills/xiaoma-foil-photo-card
python3 -m pip install numpy pillow imageio-ffmpeg
```

用别的 Agent 时，把整个文件夹放进它的 Skill 目录。这个 Agent 必须能看图。

## 使用

把照片发给 Agent 后，先选择照片格式，包含 iPhone 实况 live 和视频 mp4 （适配安卓）两个版本，等待出图即可。

## 使用许可

作者 xiaoma，© 2026 保留所有权利。个人免费使用，**不可商用**，完整条款见 [LICENSE.txt](LICENSE.txt)。

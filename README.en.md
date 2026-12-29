# Microduck Replica

**English** · [简体中文](README.md) · [Русский](README.ru.md)

## Using Studio in English

**Source preview.** The language switch is included in this branch. The [2026.12.9 software release](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-software-v2026.12.9) predates it. The [1104 image](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-replica-image-20261104) is the base for the Radxa ZERO 3W. Its name alone does not tell you which Studio version is installed.

Studio opens in Chinese by default. If your browser prefers English, accept **Switch Studio to English?** on the first visit. You can also choose **English** under **Settings (设置) → Interface language (界面语言)**. On a phone, open **More (更多) → Settings** first. Save any unfinished edits before switching. The page reloads and the browser remembers your choice.

To open the sign-in page in English, use `/?lang=en` or `/m.html?lang=en` on your Studio host. The URL overrides your saved choice for that visit. Russian is also available. The built-in voice commands remain in Chinese. Device names, saved pose names and Wi-Fi network names stay as entered.

### Optional hardware support

The 2026.12.9 optional driver bundle uses [control.69](https://github.com/fanhao375/microduck/tree/4d60c300c6d271feaafe75aa9b342cae42b4b9fe) for `robotd`, `padd-feetech` (installed as `padd`) and `mediad`. It reuses `autod`, `mapd`, `tofd` and `btd` from [control.62](https://github.com/fanhao375/microduck/tree/f7ff66ad83be8d29156f8e468d05d3857cb06c77). The [build notes](https://github.com/fanhao375/microduck/blob/534ae3c60e5c99e555118f84c4f90ec71ff108f5/docs/replica-builds.md) list all seven programs. This UI change keeps those versions.

- [Wii Remote](software/wii-remote/README.md) requires a separate Linux adapter. Hold B and press + for Start. Use Home for emergency stop with the default input map. Minus sends Select on the original adapter and LT on v2.
- [Xbox Bluetooth troubleshooting](docs/Xbox手柄蓝牙反复断线-20261208.md) is a guide in Chinese.
- The [IMX219 indoor patch](software/firmware-overrides/mediad/camera-indoor-low-gain.md) targets daemon 0.15.2. Do not apply it to control.69. The [AirPods microphone patch](software/firmware-overrides/bluez-alsa/airpods-microphone.md) requires rebuilding BlueALSA. Installing Studio alone enables neither patch.

A third-party full-robot replica project based on [Pollen Robotics' Microduck](https://pollen-robotics.com/microduck/). **The main Feetech HD-1910 + Radxa ZERO 3W build is assembled and operational, with real hardware validation.** Resources cover sourcing, printing, assembly, calibration, control and training. [Hardware demos](#the-ducks-in-action) · [Current completion scope](#where-things-stand).

## Download the image for your board

Match the full model printed on the board before downloading. **Radxa ZERO 3W** and **Orange Pi Zero 3W (A733)** use different SD card images.

| Board | Image download | First use |
|---|---|---|
| **Radxa ZERO 3W** | [ZERO 3W · 20261104 image](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-replica-image-20261104) · [Previous stable image](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-replica-image-20261027) | [ZERO 3W flashing and setup](software/image/烧录和第一次使用.md) · [Radxa Wi-Fi driver and checks](software/image/radxa-zero3w/README.en.md) |
| **Radxa Cubie A7Z** | [A7Z RC1 community pre-release (.img.xz)](https://github.com/qianruiluo/microduck-replica-a7z/releases/download/a7z-duck-image-20261212-rc1/a7z-duck-image-20261212-rc1.img.xz) · [SHA-256](https://github.com/qianruiluo/microduck-replica-a7z/releases/download/a7z-duck-image-20261212-rc1/a7z-duck-image-20261212-rc1.img.xz.sha256) | [RC1 setup (Chinese)](radxa-cubie-a7z/image/README.md) · [Release notes](https://github.com/qianruiluo/microduck-replica-a7z/releases/tag/a7z-duck-image-20261212-rc1) |
| **Orange Pi Zero 3W (Allwinner A733)** | [Orange Pi R2 preview image](https://github.com/Liangjin5437/microduck-replica/releases/tag/orangepi-zero3w-20261112-r2) | [First boot and Studio password setup](software/orangepi-zero3w/image/README.md) · Controller starts read-only. SD card boot on the A733 board awaits verification. |
| **SigmaStar board** | Planned community port; no image published yet | [Integration branch](https://github.com/fanhao375/microduck-replica/tree/community/sigmastar) · Exact board model, flashing and first-boot guide are pending. |

**Radxa ZERO 3W only.** For a new card, flash the 1104 image above. It boots with the stable software version shown on its release page. **Existing card:** Open **Studio → Settings → Software Update** to check for and install the next release. Original 1104 cards need the one-time preparation and a reboot before their first online update. [One-time setup for original cards (Chinese)](https://github.com/fanhao375/microduck-replica/blob/microduck-software-v2026.11.20/software/updater/stock1104/README.md)

**The Feetech HD-1910 build has passed real hardware validation: standing, walking, a forward roll and standing back up.** Our main build uses **15 Feetech HD-1910 servos**. We provide a **ready-to-flash system image** and the **Microduck Studio web console** for Wi-Fi setup, calibration, and remote control from a phone or computer browser.

**The first-use workflow has also been completed on real hardware:** flash the image → hotspot and Wi-Fi setup → servo and IMU calibration → gamepad pairing and e-stop test → stand and walk. [Real hardware validation records](docs/update-history.en.md#latest)

**Wiring diagram (3D, rotatable, step-by-step highlight):** [open online](https://fanhao375.github.io/microduck-replica/wiring3d/). Battery → banana board → HUB → legs / head / IMU, plus the camera, ToF, speaker and every HAT connector, so you can see exactly where each wire goes.

**Motion library (motion plaza):** [open online (Chinese)](https://fanhao375.github.io/microduck-replica/motion-plaza/). The 10 motions the duck can do, each with a simulated preview, source and license, plus a downloadable motion package. Import it on the Studio Motions page, then play it or bind it to a gamepad button.

## The ducks in action

**Real hardware motion demos**: a handstand, jumping, a forward roll and recovery, and tabletop walking. The handstand and jumping demos were added on 2026-12-07.

<table>
<tr>
<th align="center" width="280">Handstand</th>
<th align="center" width="280">Jumping</th>
<th align="center" width="280">Forward roll and recovery</th>
<th align="center" width="280">Tabletop walking</th>
</tr>
<tr>
<td align="center" valign="middle" width="280"><a href="assets/demos/2026-12-07-handstand.mp4"><img src="assets/demos/2026-12-07-handstand.gif" alt="A Feetech duck balances upside down on its head with both feet raised" width="260"></a></td>
<td align="center" valign="middle" width="280"><a href="assets/demos/2026-12-07-jumping.mp4"><img src="assets/demos/2026-12-07-jumping.gif" alt="A Feetech duck jumps and lands on a mat" width="260"></a></td>
<td align="center" valign="middle" width="280"><a href="assets/demos/2026-10-24-roll-and-rise.mp4"><img src="assets/demos/2026-10-24-roll-and-rise.gif" alt="A real duck performs a forward roll and stands back up" width="260"></a></td>
<td align="center" valign="middle" width="280"><a href="assets/demos/2026-10-24-walking.mp4"><img src="assets/demos/2026-10-24-walking.gif" alt="A Feetech duck walks on a tabletop" width="260"></a></td>
</tr>
<tr>
<td align="center" nowrap><a href="assets/demos/2026-12-07-handstand.mp4">Watch the full video (MP4, about 6 seconds)</a></td>
<td align="center" nowrap><a href="assets/demos/2026-12-07-jumping.mp4">Watch the full video (MP4, about 6 seconds)</a></td>
<td align="center" nowrap><a href="assets/demos/2026-10-24-roll-and-rise.mp4">Watch the full video (MP4, about 8 seconds)</a></td>
<td align="center" nowrap><a href="assets/demos/2026-10-24-walking.mp4">Watch the full video (MP4, about 6 seconds)</a></td>
</tr>
</table>

Scroll horizontally to see more motions. The GIFs are silent previews; click a GIF or MP4 link for the complete video and audio.

**[Download the image for your board](#download-the-image-for-your-board)** · **[First-use guide (PDF / web)](docs/上手指南/README.md)** · **[CAD and print files (Feetech roller skate update, Nov 19)](https://github.com/fanhao375/microduck-replica-cad#下载)** · **[Assembly tutorials](#-step-by-step-video-tutorials)** · **[BOM shopping list](BOM/README.md)** · **[Hardware projects](hardware/README.md)**

---

### Supported builds

- **Feetech HD-1910 + Radxa Zero 3W**: use this repository's system image and Studio web console.
- **Feetech HD-1910 + Radxa Cubie A7Z** users should start with the [community release candidate RC1](https://github.com/qianruiluo/microduck-replica-a7z/releases/tag/a7z-duck-image-20261212-rc1). It defaults to the onboard UART and the kissqy audio profile. USB URT-2 needs a separate serial port configuration. [Versions and rollback](radxa-cubie-a7z/README.md)
- **Orange Pi Zero 3W (A733)**: [community port](software/orangepi-zero3w/README.md) with Wi-Fi provisioning and Studio. Motion still needs hardware validation.
- **Dynamixel XL330**: matching CAD and assembly resources are available; use compatible runtime software.

[Choose print files and shopping list](#print-files-and-shopping-list) · [Detailed servo comparison](docs/actuator-selection.en.md)

---

## Community

A WeChat group for people working on the same thing — build progress, pitfalls, sourcing.

The code below is for the **Microduck Tech Group** (WeChat disables QR joins once a group reaches 200 members).

<div align="center">
  <img src="assets/wechat-group-microduck-tech-20261210.jpg" alt="Microduck Tech Group WeChat QR code" width="280">
  <br>
  <sub><b>Microduck Tech Group · QR code valid before 2026-12-17</b> — WeChat group codes are valid for 7 days<br>
  If it has expired, open an <a href="https://github.com/Doomking/microduck-wuxianguanghe/issues">issue</a> and I will post a fresh one</sub>
</div>

---

## Follow me

This repository is maintained by **无限光河 (Infinite Light River)**. Build progress and pitfall notes are posted on these platforms — scan to follow:

<table>
<thead>
<tr><th>Bilibili</th><th>Xiaohongshu (RED)</th><th>Douyin</th></tr>
</thead>
<tbody>
<tr>
<td align="center" valign="middle" width="210"><a href="https://space.bilibili.com/3546592221071946"><img src="assets/social/bilibili-wuxianguanghe.jpg" alt="Bilibili: 无限光河" width="200"></a><br><sub><b>无限光河</b><br>UID 3546592221071946</sub></td>
<td align="center" valign="middle" width="210"><img src="assets/social/xiaohongshu-wuxianguanghe.jpg" alt="Xiaohongshu: 无限光河" width="200"><br><sub><b>无限光河</b><br>Xiaohongshu ID 27217067205</sub></td>
<td align="center" valign="middle" width="210"><img src="assets/social/douyin-wuxianguanghe.jpg" alt="Douyin: 无限光河" width="200"><br><sub><b>@无限光河</b><br>Douyin ID doomking95</sub></td>
</tr>
</tbody>
</table>

---

## 📺 Step-by-step video tutorials

**[Bilibili series "机器鸭教程" (hand-holding MicroDuck tutorials)](https://space.bilibili.com/3546592221071946/lists/9772562?type=season)** — recorded by **无限光河**, who maintains this repository. Each episode covers one step, with the parts in hand and the matching debug console on screen. 18 episodes published as of 2026-12-29 (QR codes for the recording account are in [Follow me](#follow-me) above):

<table>
<thead>
<tr><th>Episode</th><th>Content</th><th nowrap>Length</th><th>Watch</th></tr>
</thead>
<tbody>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1HMCJzDEx4/">1</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1HMCJzDEx4/">Servo setup</a>: label all 15 servos, connect the URT-2 debug board to a computer, and let the AI assign IDs and set write protection. Right leg, left leg, then neck, head and mouth, checked by a bus-wide scan — all 15 servos done in 1 minute 21 seconds. Manual ID changes are available in the same console if you prefer not to use the AI.</td>
<td nowrap>2:06</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1HMCJzDEx4/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV16mC4zTEAp/">2</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV16mC4zTEAp/">Ankle assembly</a>: the hardest step of the build and the easiest place to break a printed part. Both ankles are assembled — bearings, lower-leg connection, pressing the servos in, fixing the feet, then the TPU shoe covers. The parts have to be softened in boiling water repeatedly; never force them. Servo numbers must not be mixed up: 14 for the right ankle, 24 for the left, and the screws must not be too long.</td>
<td nowrap>3:09</td>
<td nowrap><a href="https://www.bilibili.com/video/BV16mC4zTEAp/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV156ywzfEng/">3</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV156ywzfEng/">Leg assembly</a>: continuing up from the ankles — mounting the thigh servos, joining the shins, and fitting the bearings and tie rods. Four more servos go in, two per leg, numbered separately for the left and the right. The video also covers which way the L-shaped aluminium brackets face, how the servo leads are routed, and where M2×5 versus M2×6 screws belong. The left-right symmetry and the bearing fit are where mistakes happen most.</td>
<td nowrap>3:44</td>
<td nowrap><a href="https://www.bilibili.com/video/BV156ywzfEng/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1eeC2zUEiz/">4</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1eeC2zUEiz/">Hip assembly</a>: four servos, aluminium brackets, the rotating parts and bearings join the two legs into one frame. Left and right servo numbers must not be swapped, bearings have to seat properly, and a printed part with a proud boss can be sanded if it fits too tightly. With this episode all 10 leg servos are in (right leg 10–14, left leg 20–24) and the lower body frame is essentially complete.</td>
<td nowrap>2:44</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1eeC2zUEiz/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1THCRzfELd/">5</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1THCRzfELd/">Leg wiring</a>: eight servo leads daisy-chain the servos on each leg in number order — right leg 14→10, left leg 24→20, and the order must not be reversed. Two holes in the structural parts have to be threaded, otherwise the leads get pulled as the servos turn and the joints bind. No tools and no screws for this one — the easiest step of the build. With both legs wired, the lower-body harness is in place.</td>
<td nowrap>1:37</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1THCRzfELd/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1CPUTzYE7E/">6</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1CPUTzYE7E/">IMU installation</a>: the attitude sensor gets fixed to the battery-bay structural part in three steps — connect, align, screw — in under a minute. <strong>The IMU lead must point upwards</strong>, and the module sits low in the bay under the two standoffs. Use one of the small screws that come with the servos and do not overtighten it, or the printed part will strip. This is also one of the project's hard requirements: the IMU has to be connected before the first boot.</td>
<td nowrap>0:54</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1CPUTzYE7E/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV16qmmzuEJu/">7</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV16qmmzuEJu/">Battery bay and hub</a>: the torso comes together in five steps — fitting the hub board and battery contacts, connecting the servos and the IMU, installing the battery bay, closing the hip shell, then fitting the leg shells. The battery bay from the previous episode joins the hips here. <strong>Use flat-head screws for the hub board</strong>; protruding heads interfere with the neck assembly later, and the wiring at the front has to be tidied so it does not obstruct the neck servos. With this episode done, power and the servo bus are both in place.</td>
<td nowrap>4:06</td>
<td nowrap><a href="https://www.bilibili.com/video/BV16qmmzuEJu/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1r9mZzME14/">8</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1r9mZzME14/">Neck assembly</a>: servos 30 and 31 build the neck, which is then joined to the hips. Three things to get right: the <strong>orientation of the main servo horns</strong>, the neck's position relative to the left leg, and the clearance between the servos and the wiring. Once it is fitted, move the neck through its range by hand to check that the hub board screws and leads do not get in the way. With this episode done, the neck is joined to the body.</td>
<td nowrap>2:47</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1r9mZzME14/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1VRUYzsEKK/">9</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1VRUYzsEKK/">Head assembly</a>: four steps — fitting servos 32 and 33, then servo 34 with its mounting plate, then the mouth, and finally joining the head to the neck. Details that matter: <strong>remove the secondary servo horn before fitting each servo</strong>, seat both the large and small bearings, <strong>point the main horn of servo 34 outwards</strong>, and connect the harness in advance while leaving room to route the cable. With this episode all 15 servos are installed (10 in the legs plus 30–34 for the neck, head and mouth) and the head is complete.</td>
<td nowrap>4:04</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1VRUYzsEKK/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1rCUxzUEG9/">10</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1rCUxzUEG9/">Servo zero-position calibration</a>: the critical step after all 15 servos are wired up. Connect the URT-2 debug board, put the duck in the calibration pose, run the calibration on the debug page and finish with a standing test. Once calibrated, the physical duck and the 3D model on screen hold exactly the same pose, and moving the duck makes the model follow. <strong>Calibration turns servo torque on, so hold the duck before switching torque off</strong> — otherwise it drops as soon as it loses support.</td>
<td nowrap>3:23</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1rCUxzUEG9/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1JhSczyEhP/">11</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1JhSczyEhP/">Installing the ToF module</a>: preparing and soldering the ToF ranging module. First confirm its orientation on the face structure, check the pin order on both the HAT board and the ToF module, then solder the four leads one by one. The module is a <strong>VL53L5CX</strong>. <strong>The pin order differs between the HAT side and the ToF side, so match each wire against the silkscreen and above all do not swap SDA and SCL</strong>; the INT and LPn pads on the ToF board are left unsoldered in this step.</td>
<td nowrap>2:24</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1JhSczyEhP/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1LNUkzSEKa/">12</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1LNUkzSEKa/">Installing the camera</a>: fitting the vision module, which involves the camera, the main board and the FPC ribbon cable, in four steps — checking the orientation of all three, connecting the camera end of the cable, connecting the main-board end, then mounting the camera in the face structure and fixing the board to the back with the USB-A and HDMI ports facing out. <strong>The FPC cable is directional, so verify the contact facing on both connectors</strong> — at the camera end watch the gold contacts and do not fit the black stiffener plate backwards; at the board end insert the cable flat and fully before closing the latch.</td>
<td nowrap>1:14</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1LNUkzSEKa/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1HTUDznE6F/">13</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1HTUDznE6F/">Installing the cooling</a>: fitting the cooling system, which covers the thermal pads, the aluminium heatsink and the turbo fan, in four steps — pads on the SoC and memory chips, heatsink base covering the pads with the fins upwards, fan clipped into the heatsink slot and wired to the HAT board, then the HAT board fitted and the fan lead and camera ribbon tidied. <strong>Peel the protective film off both sides of every thermal pad</strong> — the single most commonly missed detail of the build.</td>
<td nowrap>1:20</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1HTUDznE6F/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV14NSbzKEeG/">14</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV14NSbzKEeG/">Assembling the main board stack</a>: building the core control unit by stacking the ToF, camera, Radxa Zero 3W main board, cooling and HAT board together, in six steps — fixing the ToF, fixing the camera, fixing the main board, applying the thermal pads and heatsink, fitting the fan and securing the assembly, then aligning the pin header and fixing the HAT board. Where it goes wrong: ToF orientation (up/down and front/back), the protective film on both pads, and <strong>making sure the whole pin header is aligned before the HAT board goes on</strong>. This completes the main board, vision and cooling assembly.</td>
<td nowrap>2:46</td>
<td nowrap><a href="https://www.bilibili.com/video/BV14NSbzKEeG/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1z2SuziECF/">15</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1z2SuziECF/">Assembling the microphones and speaker</a>: giving the duck ears and a mouth — two microphones and a speaker wired to the HAT board, along with the ToF and fan harness. Four steps — check the speaker and microphones and cut off the original plugs, wire the speaker, wire the two microphones, then connect the ToF and fan. <strong>The speaker takes red on the left and black on the right, while the microphones go in the opposite direction</strong>, so mind the polarity on both. The audio components and related harness on the HAT board are now complete.</td>
<td nowrap>1:48</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1z2SuziECF/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV1LuSEzXEcN/">16</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV1LuSEzXEcN/">Connecting the main board to the servos</a>: the last connection on the whole duck, linking the HAT board to the servo bus. Check the servo extension leads, swap the connector housings and refit the three wires in their original order, then connect the HAT board and tidy the internal wiring. <strong>The servo extension plugs used by the debug board and the HAT board are not interchangeable</strong>, so check them carefully before fitting. With this episode the hardware build and all wiring are finished.</td>
<td nowrap>0:49</td>
<td nowrap><a href="https://www.bilibili.com/video/BV1LuSEzXEcN/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV18G2jzwEVb/">17</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV18G2jzwEVb/">Writing the system image to the SD card</a>: with the hardware build finished, it is time to write the MicroDuck system image to an SD card and get the duck running. The episode walks through the whole flow — downloading the image, installing balenaEtcher, selecting the image, checking the target disk, flashing and verifying. Four things to watch: <strong>back up the SD card first, because flashing wipes its contents</strong>; the <code>.img.xz</code> image does not need unpacking, so select it as is; do not unplug the card while flashing, and wait for both the write and the verification to finish; only remove the reader after the green tick and "Flash completed". With the image ready, the next episode powers the duck up for the first time and connects it to Wi-Fi.</td>
<td nowrap>1:36</td>
<td nowrap><a href="https://www.bilibili.com/video/BV18G2jzwEVb/">Bilibili</a></td>
</tr>
<tr>
<td nowrap><a href="https://www.bilibili.com/video/BV13i2MzCEMQ/">18</a></td>
<td width="420"><a href="https://www.bilibili.com/video/BV13i2MzCEMQ/">First power-on and Wi-Fi setup</a>: with the image on the SD card, the duck boots for the first time. The episode walks through inserting the SD card with the power off, confirming the servo and IMU wiring, connecting 7.4 V power, joining the hotspot whose name starts with Microduck (default password <code>microduck</code>), opening <code>http://10.42.0.1:8000</code> to choose the home Wi-Fi, and checking the battery, servos, IMU, camera and ToF in the Studio console. Key points: <strong>never insert or remove the SD card while powered</strong>, and confirm the servo and IMU wiring before switching on; first use also needs the IMU coarse calibration, servo centre calibration and the main program write, and set a login password before a public demo so nearby people cannot join the hotspot and drive the duck.</td>
<td nowrap>1:53</td>
<td nowrap><a href="https://www.bilibili.com/video/BV13i2MzCEMQ/">Bilibili</a></td>
</tr>
<tr>
<td nowrap>Next</td>
<td>Servo calibration and tuning — the duck takes its first step.</td>
<td nowrap>TBA</td>
<td>—</td>
</tr>
</tbody>
</table>

### Print files and shopping list

Choose print resources for your servo version, then prepare the matching purchased parts.

| Resource | Servo version | Where to find it |
|---|---|---|
| **Print files and CAD** | **Feetech HD-1910** | [Feetech section](https://github.com/fanhao375/microduck-replica-cad#飞特-hd-1910-打印资料): print project, CAD sources and update notes |
| **Print files and CAD** | **Dynamixel XL330** | [XL330 section](https://github.com/fanhao375/microduck-replica-cad#dynamixel-xl330-打印资料): matching CAD sources and printing instructions |
| **Assembly shopping list** | **Feetech HD-1910** | **[Online preview](BOM/README.md)** · **[Download Excel](BOM/装配BOM-机械行者Robo-2026-11-02-带采购链接.xlsx)**: compiled by 机械行者Robo, dated 2026-11-02 and synced on Dec 7; 33 printed and 23 purchased items, including purchase options and links |

Mating parts from the two servo versions are not interchangeable. File versions and update dates are maintained in the respective CAD sections. This shopping list follows the Feetech build; XL330 servos and associated electronics need separate checks.

**How it is wired:** **[3D wiring diagram, live preview](https://fanhao375.github.io/microduck-replica/wiring3d/)** (the picture below opens it too). Rotate and zoom it, and step through every wire (battery → banana board → HUB → legs / head / IMU, plus the camera, ToF, speaker and each HAT connector).

Preview address: <https://fanhao375.github.io/microduck-replica/wiring3d/>

<div align="center">
  <a href="https://fanhao375.github.io/microduck-replica/wiring3d/"><img src="docs/wiring3d/preview.png" alt="Microduck 3D wiring diagram" width="420"></a>
</div>

---

## Where things stand

**Current status (reviewed 2026-12-07): the Feetech HD-1910 + Radxa ZERO 3W full-robot replica is assembled and operational; the first-use and motion workflows have passed real hardware validation.** [Recorded demos](#the-ducks-in-action) show walking, a forward roll and recovery, a handstand and jumping. On the evening of 2026-10-21, a newly assembled third duck completed the full sequence from flashing, Wi-Fi setup and calibration through gamepad pairing, e-stop testing, standing and walking. See the [hardware record](docs/update-history.en.md#latest).

**Completed replica resources include** mechanical and wiring documentation, the assembly BOM, a flashable image, Studio and gamepad control. Upstream runtime and model sources and licenses are listed in [NOTICE](NOTICE.md). Independently trained policies, other board ports and new optional features have their own validation scopes and remain ongoing development.

[Update history](docs/update-history.en.md) and [early research notes](PROGRESS.md) preserve issues and unfinished work as they stood at those dates. Check the corresponding record for the validation scope of each software release, image or board revision.

---

## 💻 Software · system image and Microduck Studio

<!-- Keep one row each for the current software and disk image. Put full release notes in the history, newest first. -->
| Date | ZERO 3W release | When to use it |
|---|---|---|
| 2026-12-03 | [Stable software 2026.12.3](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-software-v2026.12.3) | Update an existing card in Studio. Adds laser tracking: the duck's head and legs follow a red laser dot on the floor. It needs a camera plus the new companion drivers (main program, gamepad and camera daemons), installed separately under Settings → companion driver update; they are optional, can be restored to the old ones, and **have not been verified on a real duck**. Everything else works without them. A card still on 2026.11.27 through 2026.12.1 must first follow the one-time manual step in the [2026.12.2 notes](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-software-v2026.12.2). [Motion plaza](https://fanhao375.github.io/microduck-replica/motion-plaza/) |
| 2026-11-04 | [Disk image 20261104](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-replica-image-20261104) | Flash a new SD card. The release page lists the preinstalled software version and image checksum. [Flashing guide (Chinese)](docs/更新说明-20261104.md) |

<details>
<summary>Earlier software releases</summary>

- **2026-10-31** · [Mouth 34 and yaw 32 diagram correction](docs/软件修订-20261031-r1.md) · [Gamepad remapping, camera zoom and SSH guide](docs/功能软件升级-20261030.md) (Chinese)
- **2026-10-30** · [IMU diagnostics with no servos connected](docs/仅接IMU的独立诊断与软件更新-20261030.md) (Chinese)

[Full update history, downloads and verification notes](docs/update-history.en.md#software-and-image-releases)

</details>

<p align="center"><a href="software/studio/README.md"><img src="assets/studio-overview-20261025-demo.jpg" alt="Current Microduck Studio interface with simulated device readings" width="920"></a><br><sub>Studio interface demonstration with simulated device readings</sub></p>

**[Download the image for your board](#download-the-image-for-your-board)** · **[First-use guide](docs/上手指南/README.md)** · **[Studio documentation](software/studio/README.md)**

The image is free for personal non-commercial builds; see the release for component licences. Camera input defaults to a test source; see the release notes for physical camera and ToF verification limits.

---

## 🕺 Motion library · Motion plaza

Every motion the duck can do is on the **[motion plaza (Chinese)](https://fanhao375.github.io/microduck-replica/motion-plaza/)**, with a simulated preview, key frames, source and license, plus a downloadable motion package. It lists 10 motions: the factory roll, left kick, right kick, ground pick and sit / stand, plus walking, a squat, a community-contributed shimmy, and the handstand and hop that ship with software 2026.12.8. Motions still in training are listed as well.

<p align="center"><a href="https://fanhao375.github.io/microduck-replica/motion-plaza/"><img src="assets/motion-plaza-20261125.webp" alt="Microduck motion plaza: home page and all motions, sliding" width="920"></a><br><sub>The home page and the full motion list slide in turn; click to open the plaza</sub></p>

Import a downloaded package on the duck in **Studio → Motions** (software 2026.11.25 or later): play it once, or click a keycap to bind it to a gamepad button. You can also submit your own trained motions; see the plaza's submission section.

**[Open the motion plaza](https://fanhao375.github.io/microduck-replica/motion-plaza/)** · [All motions](https://fanhao375.github.io/microduck-replica/motion-plaza/#all) · [Studio motion import notes (Chinese)](https://github.com/fanhao375/microduck-replica/blob/microduck-software-v2026.11.25/software/studio/MODEL_IMPORT.md)

---

## 🔧 Mechanics · one-stop printing and assembly

**机械行者Robo maintains separate Feetech HD-1910 and Dynamixel XL330 resources.** Models, print projects and update notes live in the CAD repository; choose the files matching your servos.

| What you need | Where to find it |
|---|---|
| **Feetech HD-1910 roller skates · 2026-11-19** | 机械行者Robo updated the print project. Print two identical brackets, one for each side. Plate 6 holds four one-piece tires and uses TPU. [Download the Bambu Studio 3MF](https://raw.githubusercontent.com/fanhao375/microduck-replica-cad/2dd453f467af0469afb10a042f3cc02accc59bf3/%E6%89%93%E5%8D%B0/microduck-%E9%A3%9E%E7%89%B9%E7%89%88-BambuStudio2026-11-19.3mf) · [Feetech project on MakerWorld](https://makerworld.com.cn/zh/models/2963569-microduck#profileId-3478428) |
| **Models and print resources** | **[Feetech HD-1910 section](https://github.com/fanhao375/microduck-replica-cad#飞特-hd-1910-打印资料)** · **[XL330 section](https://github.com/fanhao375/microduck-replica-cad#dynamixel-xl330-打印资料)** |
| **Assembly tutorials** | **[Assembly manual PDF](https://github.com/fanhao375/microduck-replica-cad/blob/master/安装说明书/microduck装配安装说明书.pdf)** · **[Episode videos](#-step-by-step-video-tutorials)**; use the matching structural parts for each build |
| **Shopping list** | **[Online BOM preview](BOM/README.md)** · **[Download Excel](BOM/装配BOM-机械行者Robo-2026-11-02-带采购链接.xlsx)**: 2026-11-02 Feetech list, synced on Dec 7; XL330 servos and associated electronics need separate checks |

[CAD repository releases](https://github.com/fanhao375/microduck-replica-cad/releases) · [Build log](BUILD-LOG.en.md)

---

## 🔌 Electronics · five circuit boards

This repository provides projects for the bus IMU board, servo bus hub and battery terminal board. The main board is a **Radxa ZERO 3W**, paired with Pollen Robotics' open-source **RPI Robot HAT**.

<table>
<tr>
<th>Bus IMU board</th>
<th>Servo bus hub</th>
<th>Battery terminal board</th>
<th>Main board<br>Radxa ZERO 3W</th>
<th>Official HAT<br>RPI Robot HAT</th>
</tr>
<tr>
<td align="center" valign="middle" width="170"><a href="assets/hw/imu-to-dxl-1v0a-3d.png"><img src="assets/hw/imu-to-dxl-1v0a-3d.png" alt="Bus IMU board 3D design preview" width="160"></a></td>
<td align="center" valign="middle" width="170"><a href="assets/hw/wire-hub-1v0a-3d.png"><img src="assets/hw/wire-hub-1v0a-3d.png" alt="Servo bus hub 3D design preview" width="160"></a></td>
<td align="center" valign="middle" width="170"><a href="assets/hw/pogo-pin-1v0a-3d.png"><img src="assets/hw/pogo-pin-1v0a-3d.png" alt="Battery terminal board 3D design preview" width="160"></a></td>
<td align="center" valign="middle" width="170"><a href="assets/hw/radxa-zero3w-official.webp"><img src="assets/hw/radxa-zero3w-official.webp" alt="Official Radxa ZERO 3W board overview" width="160"></a></td>
<td align="center" valign="middle" width="170"><a href="assets/hw/rpi-robot-hat-official.png"><img src="assets/hw/rpi-robot-hat-official.png" alt="Official Pollen Robotics RPI Robot HAT rendering" width="160"></a></td>
</tr>
<tr>
<td align="center" valign="top"><a href="assets/hw/imu-to-dxl-1v0a-pcb.png">PCB preview</a><br><a href="hardware/新版/imu_to_dxl_1V0A/">Project files</a></td>
<td align="center" valign="top"><a href="assets/hw/wire-hub-1v0a-pcb.png">PCB preview</a><br><a href="hardware/新版/wire_hub_1V0A/">Project files</a></td>
<td align="center" valign="top"><a href="assets/hw/pogo-pin-1v0a-pcb.png">PCB preview</a><br><a href="hardware/新版/POGO_PIN_1V0A/">Project files</a></td>
<td align="center" valign="top"><a href="https://item.taobao.com/item.htm?id=763812025816">Buy on Taobao</a><br><a href="https://docs.radxa.com/en/zero/zero3">Documentation</a> · <a href="https://docs.radxa.com/en/zero/zero3/download#hardware-design">Design files</a></td>
<td align="center" valign="top"><a href="https://github.com/pollen-robotics/elec_RPI_Robot_HAT">KiCad sources</a><br><a href="https://github.com/pollen-robotics/elec_RPI_Robot_HAT/tree/main/production">Production files</a></td>
</tr>
</table>

The first three images are custom-board design previews; the Radxa and HAT images come from official resources. Click an image for full size; see [image credits](assets/hw/official-board-images.md). Radxa provides schematics, 2D dimensions and 3D models. See the custom projects for EasyEDA Pro files, STEP models and physical validation status.

[All hardware projects](hardware/README.md) · [Three-board notes](hardware/新版/README.md) · [Bus IMU firmware](hardware/imu_to_dxl/README.md)

---

## 🧠 Actuator modelling · Feetech's official BAM

[**Feetech's official HD-1910 BAM**](https://gitee.com/ftservo/ftservo-bam) provides actuator models and identified parameters as a reference for simulation training. This repository includes an open-source [training project](software/training/README.md) and [web training workbench](software/training-studio/README.md); see the [parameter notes](docs/HD-1910-M6参数来源.md) for the model configuration and parameter sources used here.

---

## 🖥️ Open-source training workbench · Microduck Training Studio

We also built **Microduck Training Studio**: create training experiments on a computer, view curves, pause and resume, evaluate checkpoints and export ONNX models through a browser. It runs separately from Studio on the duck.

<p align="center"><a href="software/training-studio/README.md"><img src="assets/training-studio-20261025-demo.jpg" alt="Actual Microduck Training Studio interface showing a 3D model, training controls and synthetic demo metrics" width="920"></a><br><sub>Training workbench in demo mode: the 3D view is a model preview and the curves use synthetic data</sub></p>

The real-GPU short-run, evaluation-video and model-export pipeline has been verified. Long training and physical validation of our own trained policies remain pending.

**[Training workbench and usage](software/training-studio/README.md)** · **[Action Lab guide](software/training-studio/web/custom-actions.md)** · **[Training engine](software/training/README.md)** · [Verification record](software/training-studio/docs/verification.md)

---

## 🧰 Tools · flashing, debugging and references

The [tool index](tools/README.en.md) groups utilities by the task you want to perform.

| Task | Tools and links |
|---|---|
| Flash an image | **[Rufus portable EXE](tools/rufus/rufus-4.15p.exe)** · [Flashing guide](tools/rufus/README.md) |
| Serial and servo debugging | **[Feetech FD and serial utilities](tools/飞特/README.md)** · [3D servo web console](tools/servo-web/README.md) |
| Read Feetech references or use an SDK | **[Official manuals, model specifications and SDKs](docs/飞特资料/README.md)**, with official version checks and separate offline snapshot dates |
| Test servos and investigate motion | [HD1910M tester](tools/FeeTech_HD1910M_Servo/README.md) · [STS3215 tester](tools/sts3215Servo_testtool/README.md) · [Gait analysis](tools/gait-analysis/README.md) |

---

## 🦆 Contributions from the flock

This repo is not one person's work. Merged code and bench-verified findings are credited here.

| Who | What they contributed |
|---|---|
| [@yoyojacky](https://github.com/yoyojacky) | **A Rust test tool for Feetech servos** ([PR #27](https://github.com/fanhao375/microduck-replica/pull/27), merged). A minimal STS/SCS protocol implementation of his own (framing, checksum, ping, register read/write, status parsing). The CLI scans the bus with a progress bar, reads status, moves a servo to a position, and runs single or batch tests that report position error, peak current, peak load, voltage and temperature, with a PASS/FAIL verdict — one command gives you a bench acceptance table → [`tools/sts3215Servo_testtool/`](tools/sts3215Servo_testtool/) |
| [@Abo1ish](https://github.com/Abo1ish) | **IMU board firmware + attitude view in the debug console** ([PR #32](https://github.com/fanhao375/microduck-replica/pull/32), merged). A base STM32G031 firmware for the imu_to_dxl board that Pollen never open-sourced, verified on real hardware, with host-side tests and a [`VALIDATION.md`](hardware/imu_to_dxl/firmware/VALIDATION.md) that is clear about its limits → [`hardware/imu_to_dxl/firmware/`](hardware/imu_to_dxl/firmware/). He also streams the IMU attitude over J-Link into the web debug console, so the 3D duck's body turns with the real board (`--imu-jlink`, or `--imu-demo` with no hardware) → [`tools/servo-web/`](tools/servo-web/) |
| [@yansis2026](https://github.com/yansis2026) | **Mobile console and offline voice control** ([PR #52](https://github.com/fanhao375/microduck-replica/pull/52), merged). The `/m` console provides a phone gamepad, model management, and a camera view. The phone sends microphone audio to the duck over HTTPS for onboard Vosk recognition, which works offline over the duck's hotspot. The contributor tested the workflow on their own duck. The merged revision passed software regression tests and awaits another hardware run. See the [mobile and offline guide](software/studio/deploy/OFFLINE.md). |
| [@Liangjin5437](https://github.com/Liangjin5437) | **Two board ports.** Cubie A7Z provisioning, grouped UART reads for Feetech HD-1910 and bus IMU, Studio, thermal control and image tooling ([#54](https://github.com/fanhao375/microduck-replica/pull/54)), followed by a [4:3 IMX219 preview](radxa-cubie-a7z/control/camera/README.md) tested on the contributor’s A7Z ([#58](https://github.com/fanhao375/microduck-replica/pull/58)). [Orange Pi Zero 3W (A733)](software/orangepi-zero3w/README.md) adds a preinstalled Studio, first-use password setup and a read-only controller ([#55](https://github.com/fanhao375/microduck-replica/pull/55)). |
| [@wwwgrass](https://github.com/wwwgrass) | **Studio voice, calibration and device maintenance.** Added [Doubao speech replies and browser audio previews (#61)](https://github.com/fanhao375/microduck-replica/pull/61), [mobile AI chat with head and beak movement and camera input (#62)](https://github.com/fanhao375/microduck-replica/pull/62), and [IMU mounting checks and saving in the HOME stance (#63)](https://github.com/fanhao375/microduck-replica/pull/63) with a compatible driver. Studio also gained [configuration backup and restore, safe shutdown and phone certificate download (#64)](https://github.com/fanhao375/microduck-replica/pull/64). The optional [IMX219 low-light exposure patch (#65)](https://github.com/fanhao375/microduck-replica/pull/65) has been compiled. Low-light image quality still needs a hardware check. |
| A member of the WeChat group | **Boot recipe for the Radxa Zero 3W V1.12J.** On this batch (WiFi changed to AIC8800DS2), swapping in Radxa's bootloader is not enough. He found by testing that the device tree has to come from Radxa too: **B1 bootloader + B1 DTB + Armbian 6.1.115 kernel + Trixie userland**, and got it booting → written up in the [pitfalls log](踩坑记录.md#软件) and the [image guide](tools/radxa/镜像使用说明.md) (both Chinese) |

---

## Projects from the flock

Some people build duck-related things in their own repos. The good ones get a shout-out here:

| Project | Author | What it does |
|---|---|---|
| [microduck-color-studio](https://github.com/LathamZ/microduck-color-studio) ([live demo](https://lathamz.github.io/microduck-color-studio/)) | [@LathamZ](https://github.com/LathamZ) | **A 3D color studio for the duck: settle the colors in your browser before you print.** Color each of the 70 parts, pick a material (PLA / matte / PETG / metallic / carbon fiber / TPU) and lighting to preview. Enter the filaments you already own and it recommends palettes from your stock (use what you have / add one color / acrylic accents). You can also import your own 3MF (e.g. the Feetech version) and export a **colored multi-plate 3MF** plus per-part STLs, with presets for Bambu P1S / A1 mini / H2D. Chinese and English UI, works on mobile |
| [MICDUCK_FTHD1901_REBUILD](https://github.com/fengj4780-sudo/MICDUCK_FTHD1901_REBUILD) | [@fengj4780-sudo](https://github.com/fengj4780-sudo) | **Feetech-build structural rework with optional CNC reinforcement.** Builds on our [editable SolidWorks drawings](https://github.com/fanhao375/microduck-replica-cad): adapted to the Feetech servo (written as HD1901 in that repo; the part files are HD-1910-C001), weak parts reinforced, assembly interferences fixed and some broken models repaired. **Five leg parts can be made as CNC parts** for better load paths (still being prototyped; the author estimates about ¥45 for all five including shipping); printing them instead also works and is stronger than the original. Includes a one-click 3MF (Bambu H2D, 0.4 mm, 5 plates) and the reworked SolidWorks drawings (Chinese) |
| [Microduck-kissqy](https://github.com/kissqy/Microduck-kissqy) | [@kissqy](https://github.com/kissqy) | **A reference for Feetech HD1910 training workflows and robot control.** Includes a training console, environment setup and job management guides, ONNX model export, a robot control console, firmware and demo videos. Recommended in the algorithms section for the practical training workflow |

Built something for the duck (a tool, tutorial, mod, policy…)? Open an issue with the link and we'll add it.

Want to join in: open an [issue](https://github.com/fanhao375/microduck-replica/issues) or send a PR.
Hardware, firmware, algorithms, documentation, measured data — all of it counts. **Measured data especially**: the rule in this repo is that results get recorded honestly, positive or negative.

---

## Documentation

Paths are relative to this repository's root. Mechanical CAD is maintained in a separate repository.

| Project | Repository location | Description and links |
|---|---|---|
| First use and assembly | [CAD repository](https://github.com/fanhao375/microduck-replica-cad) · [BOM/](BOM/README.md) | [First-use guide](docs/上手指南/README.md) · [Shopping list](BOM/README.md) · [Assembly videos](#-step-by-step-video-tutorials) |
| Software and image | [software/](software/README.md) | [Studio](software/studio/README.md) · [Image build](software/image/README.md) |
| Training workbench and project | [software/training-studio/](software/training-studio/README.md)<br>[software/training/](software/training/README.md) | Browser workbench, simulation environment and model export |
| Electronics and firmware | [hardware/](hardware/README.md) | [Board projects](hardware/README.md) · [IMU firmware](hardware/imu_to_dxl/README.md) |
| Debug and analysis tools | [tools/](tools/README.en.md) | [Tool index](tools/README.en.md) · Flashing, serial debugging, Feetech references and analysis |
| Documentation and records | [docs/](docs/README.en.md) | [All documentation](docs/README.en.md) · [Pitfalls](踩坑记录.md) · [Debug log](调试记录.md) · [Build log](BUILD-LOG.en.md) |
| History and community | [docs/](docs/README.en.md#research-and-archives) | [Upstream updates (Chinese)](docs/官方更新跟踪.md) · [Update history](docs/update-history.en.md) · [Community contributions](docs/community-contributions.en.md) |

---

## Licence and sources

Code, simulation assets and bundled models have separate licences. See [licensing and attribution](NOTICE.md) and the [model terms](software/image/overlay/usr/share/doc/microduck/模型说明.txt); **the replica image is for personal non-commercial builds and must not be distributed with paid products**.

This third-party project is not affiliated with or endorsed by Pollen Robotics.

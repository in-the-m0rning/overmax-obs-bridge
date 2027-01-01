"""Overmax が認識した画面（scene）の種類と、見出し用の大まかな状態（phase）の決め方"""

from __future__ import annotations

SELECT_SCENES = ("Freestyle", "Online", "OpenMatch", "LadderMatch")
PLAY_SCENES = ("Gameplay", "Paused")
# 選曲画面から Unknown がこの秒数続いたらプレイ中とみなす（プレイ画面を認識できない環境向け。0 でしない）。
# Overmax はゲームのウィンドウが非アクティブになると Unknown を送ってキャプチャを止めるので、有効にすると、
# 選曲画面のまま OBS やブラウザを操作しているだけでプレイ中になってしまう。そのため既定では使わない
DEFAULT_SELECT_GRACE = 0.0
# 前回の曲しか分からないとき（BridgeState.song_old）は、プレイ画面がこの秒数続いたら本当のプレイとみなす
# （ゲームの起動中の画面を Gameplay と誤認識するのは、実ログでは 2 秒だけ）
PLAY_CONFIRM = 5.0


def is_result(scene: str) -> bool:
    """リザルト画面か（Result・ResultFreestyle など）"""
    return scene.startswith("Result")


def compute_phase(scene: str, display_scene: str, has_song: bool, scene_for: float, select_grace: float) -> str:
    """見出し用の大まかな状態: select（選曲中）/ play（プレイ中）/ result / unknown。

    scene は Overmax の生の値、display_scene は最後に認識できた Unknown 以外の画面、scene_for は scene が続いている秒数。
    has_song は、今の曲が分かっているか（接続したときに届いた前回の曲しか無いときは False）
    """
    if is_result(display_scene):
        return "result"
    if scene in SELECT_SCENES:
        return "select"
    # Overmax はゲームの起動中の画面を 2 秒ほど Gameplay と誤認識することがあり（実ログで 3 回）、最後に認識できた画面を保つので、
    # 選曲画面に入るまでプレイ中の表示が続いてしまう。曲が届いていなければ、プレイ中とみなさない（実際のプレイでは必ず先に届いている）
    playing = "play" if has_song else "unknown"
    if scene in PLAY_SCENES:
        return playing
    # Unknown: ゲームのウィンドウが非アクティブなだけのことが多いので、最後に認識できた画面のままとみなす。
    # select_grace が 0 より大きいときだけ、選曲画面から一定時間続いたらプレイ中とみなす
    if display_scene in SELECT_SCENES:
        return "play" if 0 < select_grace <= scene_for else "select"
    if display_scene in PLAY_SCENES:
        return playing
    return "unknown"

# SPDX-License-Identifier: GPL-3.0-or-later
"""What the author judges a background by: the rules a critic reads before looking at a take.

These are the author's own corrections, kept in their words. When the author corrects a picture, the correction
goes in here (for every work) or into the work's own 基準.md in its background folder (for that work only), so
that the next picture does not repeat the mistake. A critic gets both.
"""

from __future__ import annotations

from pathlib import Path

#: The work's own rules, in its background folder: one rule a line (lines starting with - or a number), in words.
FOLDER_FILE = "基準.md"

#: id, the rule, the day the author said it.
CRITERIA: tuple[dict, ...] = (
    {
        "id": "perspective",
        "text": "パースがネームと合っていること。あおりと俯瞰を逆にしない。",
        "since": "2026-11-26",
    },
    {
        "id": "not-boxes",
        "text": "ただの箱で済ませてよいのは Blockout まで。開発では、素材がなければ詳しい形を自分で作って置く。",
        "since": "2026-11-26",
    },
    {
        "id": "far",
        "text": "遠景があること。開発の絵が Blockout とほぼ変わらないのはだめ。",
        "since": "2026-11-26",
    },
    {
        "id": "realism",
        "text": "写実性を上げる。物が、それと分かる形と細かさを持つこと。",
        "since": "2026-11-26",
    },
    {
        "id": "line-is-boundary",
        "text": "線は境界。境界が深いほど太く、境界が浅いほど細い（ここでいう線はハッチングとは別）。",
        "since": "2026-11-26",
    },
    {
        "id": "near-by-shape",
        "text": "線を使えるのは、近景でオブジェクトをシェイプやシルエットで認識させたい場合。",
        "since": "2026-11-26",
    },
    {
        "id": "middle-by-negative-space",
        "text": "中景は、ネガティブスペースで描写したときに、描いているものが認識できるのが好ましい。",
        "since": "2026-11-26",
    },
    {
        "id": "far-without-lines",
        "text": "遠景は、線での表現はほぼなくなる。",
        "since": "2026-11-26",
    },
    {
        "id": "natural-by-shade",
        "text": "木のような自然物は、輪郭線ではなく陰での表現を優先する。",
        "since": "2026-11-27",
    },
    {
        "id": "reads-without-context",
        "text": "コンテキストがない状態で完成した絵を見たときに、何が描いてあるか十分に判断できること。",
        "since": "2026-11-28",
    },
    {
        "id": "townscape-of-the-setting",
        "text": "町並みは舞台の土地のものであること。舞台は日本なのに、住宅街の町並みが日本じゃないのはだめ。",
        "since": "2026-11-28",
    },
    {
        "id": "realism-toward-a-target",
        "text": "まだ全然リアリティがない。写実性を上げた絵（目標の絵）を用意し、その結果に近づくように進める。",
        "since": "2026-11-30",
    },
    {
        "id": "near-shadows-hatched",
        "text": "影の描き方の既定は、トーンのまま近景の影にハッチングを重ねる（トーン＋近景の影にハッチ）。",
        "since": "2026-12-02",
    },
    {
        "id": "compare-without-context",
        "text": "コンテキストがない状態で（目標の絵と）比較評価し、何が足りないかを評価し、評価を元に改善ループをさらにまわす。",
        "since": "2026-12-01",
    },
    {
        "id": "production-from-the-name",
        "text": "name-studio からの指示を受けて、本番に耐えうる背景画像を出力できること。妥当性確認を怠らない。",
        "since": "2026-12-02",
    },
    {
        "id": "manga-touch",
        "text": "漫画のタッチ・ハッチングなどの設定があること（CG の連続した灰色やノイズではなく、漫画の線・トーン・ベタで仕上がる）。",
        "since": "2026-12-02",
    },
    {
        "id": "plan-is-natural",
        "text": "作成した俯瞰図に違和感がなく、整合性・合理性があること（物の置き方・カメラの位置が実際の場所として成り立つ）。",
        "since": "2026-12-02",
    },
    {
        "id": "human-centred",
        "text": "人間中心主義として構築されていること（人が立ち、座り、通り、使える場所。コマの人物とセリフを邪魔しない）。人間が見たときに自然に見えること。",
        "since": "2026-12-02",
    },
    {
        "id": "figure-size-is-expression",
        "text": "ネームの人物の大きさは、漫画の表現（強調・デフォルメ・寄り）で実際と変わることがある。人物の描いた大きさから距離やカメラの高さを決めつけず、アイレベル・定規・物を先に使い、人物は目安にとどめる。大きさが合わないことを描き直しの理由にしない。",
        "since": "2026-12-03",
    },
    {
        "id": "pass-is-print-ready",
        "text": "道具の合格の線は段階ごと。1) Blockout の確認: 照合 OK で作者が構図を決める（いきなり完成を目指すと長くかかるので、必ずここで確かめる）。2) 下絵の提案: この絵を作っていない評価役（仕上げ・人物・ネーム・俯瞰図の観点）の平均が 5 段階で 3.5 以上・blocker 0 なら、作者への提案として出せる。3) 完成: 平均 4 以上・major 0 で、そのまま原稿に使える仕上げ。数字（照合・線の太さ・密度）が合っていても合格と言わない。素材（部屋の家具・町の窓など）の作り込みも含む。評価役は構図（カメラ・物と人物の置き場所がラフと合うか）と描き方（その構図のまま、線・トーン・ベタ・影・素材が使えるか）を分けて採点し、段階 2・3 のゲートは描き方の点で見る（構図は段階 1 で作者が決めるので、構図の点は道具の Blockout 案の目安。2026-12-04 作者の決定）。",
        "since": "2026-12-03",
    },
    {
        "id": "fill-in-what-is-not-named",
        "text": "作者は絵の中の物をすべて指示するとは限らない。指示にない物（部屋の家具・机の上の小物・壁の小物・庭の木など）は道具が場所に合わせて補う。補う素材・生成コード・ジオメトリノード・テクスチャ・シェーダ・背景は CC0 か同等の、無料で商用に使えるものだけ（ライセンスは常にクリアに）。作者に提案する案は作者が確定した指示から作る（2026-12-04 作者の答え）。",
        "since": "2026-12-04",
    },
)


def folder_criteria(folder: Path | None) -> list[dict]:
    """The work's own rules from its 基準.md: every list line is one rule."""
    if not folder:
        return []
    path = Path(folder) / FOLDER_FILE
    if not path.exists():
        return []
    out = []
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if line.startswith(("-", "・", "*")):
            text = line[1:].strip()
        elif line[:1].isdigit() and "." in line[:4]:
            text = line.split(".", 1)[1].strip()
        else:
            continue
        if text:
            out.append({"id": f"work-{len(out) + 1}", "text": text, "from": FOLDER_FILE})
    return out


def all_criteria(folder: Path | None = None) -> list[dict]:
    return [dict(c) for c in CRITERIA] + folder_criteria(folder)

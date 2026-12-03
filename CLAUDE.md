# name-blockout で仕事をするときの決まり

ネームの指示から、Blender で漫画の背景（線・トーン・ベタ）を作る道具です。流れは [docs/phases.md](docs/phases.md)。

## まず読む: 要求定義書

- [docs/requirements.md](docs/requirements.md) — この道具の目的（「目的は、このツールの完成」）、下位要求（NB）と要求仕様、合格の段階ゲート
- プロジェクト全体の目的・上位要求・制約・進め方の正本: name-studio の [docs/requirements/README.md](https://github.com/nanikasheila/name-studio/blob/main/docs/requirements/README.md)

要求を変える・足すときは、先に要求定義書を直し、同じ PR に入れます（`pytest tests/test_requirements_doc.py` が書式を確かめます）。
作者の絵への直しの言葉は、これまでどおり `criteria.py` か `基準.md` へ。道具の要求にかかわるなら要求定義書にも。

## 単位と向き

- 長さは m、角度は度、紙面は mm（左上が原点、右が x、下が y）。
- 場の座標は Z が上。X は消失点 1 の向き。物の正面は −Y。
- Blender は画面なしで動かす（`blender -b --factory-startup --python src/name_blockout/blender/run.py -- <コマンド>`、または bpy のモジュール）。`.blend` を手で直さない。同じ指示なら同じ絵になること。

## 数字が先、形は後

- 3D を組む前に `name-blockout top` で俯瞰図を出し、カメラ・物の置き場所と大きさを数字で確かめる。直しは `answer --set` で数字にして残す。
- 形を作る・直すときは `name-blockout parts` で寸法表と三面図を出し、浮いている部品がないことを確かめる（すき間 0）。
- 目で見て「合っている」と言わない。照合（`check.json`）、線の太さ（`lines`）、密度（`density.py`）の数字で言う。
- 直しは「どこを・何から・何へ」を数字で書く。数字のない直しは次に同じ所でつまずく。

## 作った側は採点しない

- 描いた絵の良し悪しを、作った会話の中で決めない。`name-blockout critique` で一式を作り、この絵を作っていない講評役（まっさらな会話、または作者）に渡す。問題は最大 5 つ、直しは数字で、3 回まで。3 回直したら作者に見せる。
- 作者に絵を見せる前に、`name-blockout read` で「絵だけ」の一式を作り、この作品を何も知らない読み手（まっさらな会話）に渡す。読み手が判断できなかった所・指示と食い違った所は、絵が伝えていない所。数字（照合・軒数）が合っていても、それで「できた」と言わない。
- 作者が絵を見て直しを言ったら、その言葉を `src/name_blockout/criteria.py`（道具全体）か、作業フォルダーの `基準.md`（その作品だけ）に足す。足してから直す。

## してはいけないこと

- 作者の原稿・ネーム・素材の絵をリポジトリに入れない。テストと例は合成のデータだけ。
- 元のファイルに書かない。写しで作業する。
- 素材とアドオンは、無料で商用に使えるものだけ。1 件ずつライセンスと出どころを確かめて記録する（[docs/assets.md](docs/assets.md)・[docs/tools.md](docs/tools.md)）。ライセンスのない・非商用限定のコードは写さない。
- テストを飛ばして緑にしない。

## 確かめ方

```sh
pip install -e ".[test,blender]"
pytest -q
ruff check src tests && ruff format --check src tests
```

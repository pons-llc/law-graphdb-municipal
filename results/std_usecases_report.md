# 自治体システム標準化 × グラフDB ユースケース検証レポート

法令グラフ（80 法令）に、標準仕様書 21 本＋共通仕様（版・機能要件・FAQ）と、データ要件・連携要件（業務間連携・データ項目）を重ねたグラフで、4 つの課題を Cypher で解いた記録です。データは 2026-12-08 時点です。

### グラフ規模（標準化レイヤと法令の主要部分）

| 要素 | 件数 |
|---|---|
| IN_VERSION | 76867 |
| DataItem | 56351 |
| GROUNDED_IN | 47487 |
| CARRIES | 23068 |
| Requirement | 18685 |
| Article | 11993 |
| REALIZES | 2572 |
| Link | 1865 |
| SENDS | 1865 |
| ABOUT | 1596 |
| Faq | 756 |
| FLOWS | 424 |
| CITES_ARTICLE | 363 |
| NEXT | 322 |
| SpecVersion | 156 |
| Business | 93 |
| Law | 80 |
| IMPLEMENTS_BIZ | 37 |
| BASED_ON | 37 |
| Spec | 23 |
| Affair | 18 |
| COVERS | 18 |
| PRIMARY_LAW | 18 |


## S1 機能要件と根拠法令の関係

**業務上の狙い**: 要件ごとに根拠条文を引けるようにし、法令改正時の確認範囲や、要件の妥当性確認（根拠のない独自要件の発見）に使う。


**S1-1 仕様書ごとの根拠条文の付き方（最新版）**

| 仕様書 | 版 | 要件数 | 明示引用あり | 明示率 | 推定1位が主たる法令 |
|---|---|---|---|---|---|
| 選挙人名簿管理システム標準仕様書 | 1.4 | 704 | 64 | 9.1 | 18.8 |
| 住民記録システム標準仕様書 | 6.1 | 530 | 39 | 7.4 | 44.9 |
| 戸籍附票システム標準仕様書 | 3.1 | 265 | 18 | 6.8 | 51.3 |
| 国民年金システム標準仕様書 | 1.5 | 419 | 15 | 3.6 | 83.5 |
| 戸籍情報システム標準仕様書 | 6.0 | 639 | 10 | 1.6 | 25.7 |
| 生活保護システム標準仕様書 | 2.3 | 1871 | 28 | 1.5 | 66.2 |
| 障害者福祉システム標準仕様書 | 6.0 | 1442 | 21 | 1.5 | 36.5 |
| 児童扶養手当システム標準仕様書 | 4.0 | 504 | 7 | 1.4 | 71.2 |
| 介護保険システム標準仕様書 | 6.0 | 1431 | 14 | 1.0 | 19.5 |
| 税務システム標準仕様書 | 6.0 | 2523 | 23 | 0.9 | 50.7 |
| 児童手当システム標準仕様書 | 2.0 | 406 | 2 | 0.5 | 99.3 |
| 印鑑登録システム標準仕様書 | 3.3 | 259 | 1 | 0.4 | 0.0 |
| 国民健康保険システム標準仕様書 | 1.7 | 2706 | 12 | 0.4 | 11.2 |
| 健康管理システム標準仕様書 | 5.0 | 589 | 2 | 0.3 | 14.3 |
| 後期高齢支援システム標準仕様書 | 1.4 | 445 | 0 | 0.0 | 68.3 |
| 子ども・子育て支援システム標準仕様書 | 2.1 | 679 | 0 | 0.0 | 40.8 |
| 人口動態調査事務システム標準仕様書 | 3.0 | 313 | 0 | 0.0 | 32.3 |
| 火葬等許可事務システム標準仕様書 | 3.0 | 75 | 0 | 0.0 | 17.3 |
| 特定健診等システム標準仕様書 | 1.1 | 288 | 0 | 0.0 | 94.1 |

<details><summary>Cypher</summary>

```cypher
MATCH (s:Spec)<-[:IN_SPEC]-(r:Requirement) WHERE NOT r.deleted AND NOT s.common
OPTIONAL MATCH (r)-[:CITES_ARTICLE]->(a:Article)
OPTIONAL MATCH (r)-[g:GROUNDED_IN {rank: 1}]->(b:Article)
OPTIONAL MATCH (s)-[:PRIMARY_LAW]->(pl:Law)
WITH s, pl, r, count(DISTINCT a) AS ex, collect(DISTINCT b.law_id)[0] AS top1law
RETURN s.name AS 仕様書, s.latest AS 版, count(r) AS 要件数,
       sum(CASE WHEN ex > 0 THEN 1 ELSE 0 END) AS 明示引用あり,
       round(100.0 * sum(CASE WHEN ex > 0 THEN 1 ELSE 0 END) / count(r), 1) AS 明示率,
       round(100.0 * sum(CASE WHEN top1law = pl.law_id THEN 1 ELSE 0 END) / count(r), 1) AS 推定1位が主たる法令
ORDER BY 明示率 DESC
```
</details>


**S1-2 複数の仕様書から明示的に引用される条文**

| 条文 | 見出し | 仕様書数 | 要件数 | 仕様書 |
|---|---|---|---|---|
| 公職選挙法 第三十条の十三 （在外選挙人名簿の修正等に関する通知等） | 在外選挙人名簿の修正等に関する通知等 | 3 | 3 | 戸籍情報システム標準仕様書, 戸籍附票システム標準仕様書, 選挙人名簿管理システム標準仕様書 |
| 地方税法 第十七条の五 （更正、決定等の期間制限） | 更正、決定等の期間制限 | 2 | 5 | 税務システム標準仕様書, 国民健康保険システム標準仕様書 |
| 住民基本台帳法 第十九条 （戸籍の附票の記載の修正等のための市町村長間の通知） | 戸籍の附票の記載の修正等のための市町村長間の通知 | 2 | 4 | 住民記録システム標準仕様書, 戸籍附票システム標準仕様書 |
| 住民基本台帳法 第十七条の二 （戸籍の附票の記載事項の特例等） | 戸籍の附票の記載事項の特例等 | 2 | 4 | 戸籍附票システム標準仕様書, 選挙人名簿管理システム標準仕様書 |
| 住民基本台帳法施行令 第十三条の二 （住民票の改製に関する手続） | 住民票の改製に関する手続 | 2 | 2 | 住民記録システム標準仕様書, 戸籍附票システム標準仕様書 |
| 住民基本台帳法施行令 第十五条 （住民票の写しを交付する場合の記載） | 住民票の写しを交付する場合の記載 | 2 | 2 | 住民記録システム標準仕様書, 戸籍附票システム標準仕様書 |

<details><summary>Cypher</summary>

```cypher
MATCH (s:Spec)<-[:IN_SPEC]-(r:Requirement)-[:CITES_ARTICLE]->(a:Article)
WITH a, collect(DISTINCT s.name) AS specs, count(DISTINCT r) AS n
WHERE size(specs) >= 2
RETURN a.law_title + ' ' + a.label AS 条文, a.caption AS 見出し, size(specs) AS 仕様書数, n AS 要件数, specs AS 仕様書
ORDER BY 仕様書数 DESC, 要件数 DESC LIMIT 15
```
</details>


**S1-3 逆引きの例: 住民基本台帳法第22条（転入届）を根拠とする要件（明示＋推定）**

| 仕様書 | 機能ID | 方法 | 類似度 | 要件 |
|---|---|---|---|---|
| 住民記録システム標準仕様書 | 0010178 | 推定 | 0.89 | 未届転入の場合、転入前住所欄には未届の住所のうち直近のものを記載し、その末尾に(未届)と記載すること。 |
| 住民記録システム標準仕様書 | 0010155 | 推定 | 0.889 | 転入に関する異動事由は1.2.2で規定する「国内転入」「国外転入等」から、転出に関する異動事由は1.2.2で規定する「国 |
| 住民記録システム標準仕様書 | 0010163 | 推定 | 0.886 | 日本人又は外国人が転入したときは、「住所を定めた年月日」を除き、1.1.1(日本人住民データの管理)又は1.1.2(外国 |
| 住民記録システム標準仕様書 | 0010164 | 推定 | 0.884 | 転居していない場合の「住所を定めた年月日」は「住民となった年月日」と同じであるため、データ上は「住所を定めた年月日」は「 |
| 住民記録システム標準仕様書 | 0010247 | 推定 | 0.882 | 未届転入の場合、転入前住所欄には未届の住所のうち直近のものを記載し、その末尾に(未届)と記載すること。 最終登録住所地は |
| 住民記録システム標準仕様書 | 0010179 | 推定 | 0.88 | 最終登録住所地は(住民票記載事項ではない)データ項目として入力できること。 |
| 選挙人名簿管理システム標準仕様書 | 0060200 | 推定 | 0.877 | 住民異動情報更新 |
| 選挙人名簿管理システム標準仕様書 | 0060207 | 推定 | 0.877 | 住民異動情報更新 |
| 選挙人名簿管理システム標準仕様書 | 0060206 | 推定 | 0.877 | 住民異動情報更新 |
| 選挙人名簿管理システム標準仕様書 | 0060199 | 推定 | 0.877 | 住民異動情報更新 |
| 選挙人名簿管理システム標準仕様書 | 0060008 | 推定 | 0.875 | 住民異動情報反映 |
| 選挙人名簿管理システム標準仕様書 | 0060061 | 推定 | 0.875 | 住民異動情報反映 |
| 選挙人名簿管理システム標準仕様書 | 0060063 | 推定 | 0.875 | 住民異動情報反映 |
| 選挙人名簿管理システム標準仕様書 | 0060060 | 推定 | 0.875 | 住民異動情報反映 |
| 選挙人名簿管理システム標準仕様書 | 0060058 | 推定 | 0.875 | 住民異動情報反映 |

<details><summary>Cypher</summary>

```cypher
MATCH (a:Article {uid: '342AC0000000081#22'})
CALL (a) {
  MATCH (r:Requirement)-[:CITES_ARTICLE]->(a) RETURN r, '明示' AS 方法, null AS score
  UNION
  MATCH (r:Requirement)-[g:GROUNDED_IN]->(a) WHERE g.rank = 1 RETURN r, '推定' AS 方法, g.score AS score
}
MATCH (r)-[:IN_SPEC]->(s:Spec)
RETURN s.name AS 仕様書, r.req_id AS 機能ID, 方法, round(score, 3) AS 類似度, left(r.text, 60) AS 要件
ORDER BY 方法, 類似度 DESC LIMIT 15
```
</details>


**S1-4 根拠条文の推定: 方式比較**（正解 = 要件中の明示的な条文引用。275 要件・363 本。クエリからは条文番号を除いた）

| 方式 | Hit@1 | Hit@5 | Hit@10 | MRR@10 |
|---|---|---|---|---|
| 全文検索（全法令） | 0.20 | 0.34 | 0.42 | 0.26 |
| ベクトル（全法令） | 0.16 | 0.37 | 0.41 | 0.24 |
| ハイブリッド（全法令） | 0.26 | 0.42 | 0.46 | 0.33 |
| グラフで法令を絞ったベクトル | 0.23 | 0.45 | 0.51 | 0.32 |
| グラフで法令を絞ったハイブリッド | 0.27 | 0.49 | 0.59 | 0.37 |


グラフでの絞り込み（仕様書→事務→根拠法令、主たる法令、その施行令・施行規則）が正解の法令を含む割合: 0.96


## S2 制度改正が複数の標準化対象事務に及ぼす影響

**業務上の狙い**: 法令改正（条文・概念）を起点に、影響を受ける仕様書・事務を洗い出し、各府省の仕様書改定の漏れや時期のずれを確認する。実際に後の版で要件が追加・修正された仕様書を正解として、グラフの各経路の予測精度を測る。


**S2 事例: 戸籍法改正（氏名の振り仮名）**（起点の法令: 戸籍法、戸籍法施行規則。概念語: `振り仮名|ふりがな|フリガナ`）

正解（後の版で、この概念を含む要件が追加・修正・削除された仕様書）: fuhyo, inkan, jifu, jumin, kaigo, koseki, kosodate, kouki, zeimu（9 本）

| 経路 | 予測 | 正解と一致 | 適合率 | 再現率 | 予測した仕様書 |
|---|---|---|---|---|---|
| L1 事務の根拠法令 | 3 | 1 | 0.33 | 0.11 | jinkou, kasou, koseki |
| L2 条文の明示引用 | 3 | 3 | 1.0 | 0.33 | fuhyo, jumin, koseki |
| L3 推定根拠（1位） | 3 | 1 | 0.33 | 0.11 | jinkou, kasou, koseki |
| D1 データ連携（該当項目を受け取る業務） | 3 | 1 | 0.33 | 0.11 | fuhyo, jinkou, kasou |
| グラフ全経路の和 | 5 | 3 | 0.6 | 0.33 | fuhyo, jinkou, jumin, kasou, koseki |
| （比較）全文検索 上位50要件 | 4 | 4 | 1.0 | 0.44 | fuhyo, jifu, jumin, koseki |


**S2 事例: 住民基本台帳法施行令改正（旧氏の記載）**（起点の法令: 住民基本台帳法施行令、住民基本台帳法。概念語: `旧氏`）

正解（後の版で、この概念を含む要件が追加・修正・削除された仕様書）: inkan, jumin, koseki, nenkin, zeimu（5 本）

| 経路 | 予測 | 正解と一致 | 適合率 | 再現率 | 予測した仕様書 |
|---|---|---|---|---|---|
| L1 事務の根拠法令 | 6 | 2 | 0.33 | 0.4 | fuhyo, jinkou, jumin, kasou, koseki, senkyo |
| L2 条文の明示引用 | 3 | 1 | 0.33 | 0.2 | fuhyo, jumin, senkyo |
| L3 推定根拠（1位） | 6 | 2 | 0.33 | 0.4 | fuhyo, jinkou, jumin, kasou, koseki, senkyo |
| D1 データ連携（該当項目を受け取る業務） | 11 | 3 | 0.27 | 0.6 | common_func, inkan, kaigo, kenko, kenshin, kokuho, nenkin, seiho, senkyo, shogai, zeimu |
| グラフ全経路の和 | 16 | 5 | 0.31 | 1.0 | common_func, fuhyo, inkan, jinkou, jumin, kaigo, kasou, kenko, kenshin, kokuho, koseki, nenkin, seiho, senkyo, shogai, … |
| （比較）全文検索 上位50要件 | 8 | 1 | 0.12 | 0.2 | fuhyo, jidouteate, jumin, kenko, kenshin, kokuho, kouki, senkyo |


**S2 事例: 森林環境税の創設（地方税法ほか）**（起点の法令: 地方税法、地方税法施行令。概念語: `森林環境税`）

正解（後の版で、この概念を含む要件が追加・修正・削除された仕様書）: zeimu（1 本）

| 経路 | 予測 | 正解と一致 | 適合率 | 再現率 | 予測した仕様書 |
|---|---|---|---|---|---|
| L1 事務の根拠法令 | 1 | 1 | 1.0 | 1.0 | zeimu |
| L2 条文の明示引用 | 3 | 1 | 0.33 | 1.0 | kaigo, kokuho, zeimu |
| L3 推定根拠（1位） | 1 | 1 | 1.0 | 1.0 | zeimu |
| D1 データ連携（該当項目を受け取る業務） | 10 | 1 | 0.1 | 1.0 | jidouteate, jifu, kaigo, kokuho, kosodate, kouki, nenkin, seiho, shogai, zeimu |
| グラフ全経路の和 | 10 | 1 | 0.1 | 1.0 | jidouteate, jifu, kaigo, kokuho, kosodate, kouki, nenkin, seiho, shogai, zeimu |
| （比較）全文検索 上位50要件 | 2 | 1 | 0.5 | 1.0 | common_func, zeimu |

<details><summary>Cypher: L1 事務の根拠法令</summary>

```cypher
MATCH (l:Law) WHERE l.title IN $laws
MATCH (l)<-[:BASED_ON]-(:Affair)<-[:COVERS]-(s:Spec) RETURN collect(DISTINCT s.spec_id) AS specs
```
</details>

<details><summary>Cypher: L2 条文の明示引用</summary>

```cypher
MATCH (l:Law) WHERE l.title IN $laws
MATCH (l)-[:HAS_ARTICLE]->(:Article)<-[:CITES_ARTICLE]-(:Requirement)-[:IN_SPEC]->(s:Spec)
RETURN collect(DISTINCT s.spec_id) AS specs
```
</details>

<details><summary>Cypher: L3 推定根拠（1位）</summary>

```cypher
MATCH (l:Law) WHERE l.title IN $laws
MATCH (l)-[:HAS_ARTICLE]->(:Article)<-[:GROUNDED_IN {rank: 1}]-(r:Requirement)-[:IN_SPEC]->(s:Spec)
WITH s, count(r) AS n WHERE n >= 3
RETURN collect(DISTINCT s.spec_id) AS specs
```
</details>

<details><summary>Cypher: D1 データ連携（該当項目を受け取る業務）</summary>

```cypher
MATCH (l:Law) WHERE l.title IN $laws
MATCH (l)<-[:BASED_ON]-(:Affair)<-[:COVERS]-(s0:Spec)-[:IMPLEMENTS_BIZ]->(b0:Business)
WITH collect(DISTINCT b0) AS seeds
UNWIND seeds AS b0
MATCH (b0)-[:SENDS]->(k:Link)-[:TO]->(b1:Business)<-[:IMPLEMENTS_BIZ]-(s:Spec)
WHERE any(x IN coalesce(k.items, []) WHERE x =~ ('.*(' + $kw + ').*'))
RETURN collect(DISTINCT s.spec_id) AS specs
```
</details>

<details><summary>Cypher: 正解</summary>

```cypher
MATCH (s:Spec)<-[:IN_SPEC]-(r:Requirement)-[v:IN_VERSION]->(:SpecVersion)
WHERE (r.text =~ ('.*(' + $kw + ').*') OR r.func_name =~ ('.*(' + $kw + ').*')) AND v.change IN $changed
RETURN collect(DISTINCT s.spec_id) AS specs
```
</details>


**S2-2 根拠法令を共有する標準化対象事務（法改正 1 本で複数事務に波及しうる組合せ）**

| 法令 | 事務数 | 政令の号 | 仕様書 |
|---|---|---|---|
| 住民基本台帳法 | 4 | 3, 4, 6, 8 | 住民記録システム標準仕様書, 戸籍附票システム標準仕様書, 選挙人名簿管理システム標準仕様書, 人口動態調査事務システム標準仕様書, 戸籍情報システム標準仕様書, 火葬等許可事務システム標準仕様書 |
| 児童福祉法 | 3 | 2, 10, 13 | 子ども・子育て支援システム標準仕様書, 健康管理システム標準仕様書, 障害者福祉システム標準仕様書 |
| 公職選挙法 | 3 | 4, 6, 8 | 戸籍附票システム標準仕様書, 選挙人名簿管理システム標準仕様書, 人口動態調査事務システム標準仕様書, 戸籍情報システム標準仕様書, 火葬等許可事務システム標準仕様書 |
| 子ども・子育て支援法 | 2 | 2, 10 | 子ども・子育て支援システム標準仕様書, 健康管理システム標準仕様書 |
| 国民年金法 | 2 | 13, 17 | 障害者福祉システム標準仕様書, 国民年金システム標準仕様書 |

<details><summary>Cypher</summary>

```cypher
MATCH (l:Law)<-[:BASED_ON]-(a:Affair)
WITH l, collect(a.no) AS affairs WHERE size(affairs) >= 2
OPTIONAL MATCH (s:Spec)-[:COVERS]->(x:Affair) WHERE x.no IN affairs
RETURN l.title AS 法令, size(affairs) AS 事務数, affairs AS 政令の号, collect(DISTINCT s.name) AS 仕様書
ORDER BY 事務数 DESC
```
</details>


## S3 標準仕様書の改定に伴う過去の FAQ の有効性

**業務上の狙い**: FAQ の回答が、その後の仕様書改定で古くなっていないかを確認する。FAQ が対象とする要件が、FAQ 掲載後の版で変わったものを『要確認』とする。


**S3-1 税務 FAQ の版ごとの件数と、次の版への引き継ぎ**

| FAQの版 | 件数 | 次の版に残る | うち回答が変わった |
|---|---|---|---|
| 1.0 | 29 | 19 | 12 |
| 2.0 | 40 | 40 | 5 |
| 2.1 | 42 | 42 | 0 |
| 3.0 | 42 | 42 | 11 |
| 4.0 | 44 | 44 | 26 |
| 4.1 | 44 | 37 | 29 |
| 5.0 | 48 | 48 | 0 |
| 5.1 | 50 | 50 | 0 |
| 6.0 | 50 | 0 | 0 |

<details><summary>Cypher</summary>

```cypher
MATCH (f:Faq {spec_id: 'zeimu'})
OPTIONAL MATCH (f)-[:NEXT]->(n:Faq)
RETURN f.faq_version AS FAQの版, count(f) AS 件数, count(n) AS 次の版に残る,
       sum(CASE WHEN n IS NOT NULL AND n.answer <> f.answer THEN 1 ELSE 0 END) AS うち回答が変わった
ORDER BY FAQの版
```
</details>


**S3-2 『要確認』フラグの当たり具合**（税務 FAQ、第1.0〜5.1版の 339 件。フラグ = 対応づけた要件（類似度 1 位）が後の版で変わった。正解 = その FAQ が次の FAQ 版で削除されたか回答が変わった）

| | FAQ が変わった | FAQ は変わらず |
|---|---|---|
| 要確認フラグあり | 12 | 56 |
| フラグなし | 88 | 183 |

適合率 0.18、再現率 0.12（FAQ が変わった割合 = 0.29）

<details><summary>Cypher</summary>

```cypher
MATCH (f:Faq {spec_id: 'zeimu'})-[a:ABOUT {rank: 1}]->(r:Requirement)
WHERE f.faq_version < $last
MATCH (sv:SpecVersion {spec_id: 'zeimu'}) WHERE sv.version = f.faq_version
OPTIONAL MATCH (r)-[v:IN_VERSION]->(w:SpecVersion) WHERE w.ord > sv.ord AND v.change IN $changed
WITH f, r, a, count(w) > 0 OR (r.deleted AND r.last_version >= f.faq_version) AS req_changed
OPTIONAL MATCH (f)-[:NEXT]->(n:Faq)
WITH f, r, a, req_changed, n IS NULL OR n.answer <> f.answer AS faq_changed
RETURN f.key AS key, f.faq_version AS ver, a.score AS score, req_changed, faq_changed
```
</details>


**S3-3 最新（第6.0版）の税務 FAQ のうち、掲載後に対象要件が変わったもの（要確認リスト）**

| No | 初出 | 質問 | 対象要件 | 類似度 | 要件の変更 |
|---|---|---|---|---|---|
| 37 | 2.0 | 本編の表_[標準様式・帳票・共通項目]の項番2「旧氏・通称型」と項番5「宛名氏名型」に通称名の記載が | 0160120 | 0.92 | 3.0:新規追加 |
| 14 | 1.0 | 地方団体によっては、総合窓口による住民サービスを行っており、住民票や課税・納税にかかる証明を一つの画 | 0100742 | 0.892 | 4.0:修正 |
| 34 | 2.0 | 都道府県や国の行政機関への報告等については、どのように対応するのかご教示ください。 | 0120354 | 0.888 | 5.0:修正 |
| 28 | 2.0 | 現行運用では、外部委託している大量出力帳票の宛先部分(窓あき領域)に宛名番号や連番等の管理番号を印字 | 0160127 | 0.887 | 3.0:新規追加 |
| 24 | 1.0 | 税制改正や運用上の理由から、標準仕様書に機能等の記載追加が必要となった場合の手続きを教えてください。 | 0120353 | 0.886 | 5.0:分割 |
| 29 | 2.0 | 通知書番号を構成する番号体系の一部や、帳票レイアウト外などに、便宜上、宛名番号を使用できますか。 | 0160129 | 0.882 | 3.0:修正 |
| 26 | 1.0 | 指定都市の帳票に係る要件(帳票要件、印字項目・諸元表、帳票レイアウト)はどのように定義されていますか | 0160130 | 0.879 | 4.0:修正・補記 |
| 30 | 2.0 | 標準仕様書にて封筒のレイアウトが定義されていますが、封筒サイズ等について地方団体の裁量で変更できます | 0160127 | 0.869 | 3.0:新規追加 |
| 4 | 1.0 | 標準仕様書の対象外にしているサブシステムの調達については、各地方団体の判断で標準準拠システム外のシス | 0120340 | 0.866 | 5.0:修正 |

<details><summary>Cypher</summary>

```cypher
MATCH (f:Faq {spec_id: 'zeimu', faq_version: '6.0'})
MATCH (first:Faq {fid: f.fid}) WHERE NOT ()-[:NEXT]->(first)
MATCH (f)-[a:ABOUT {rank: 1}]->(r:Requirement)
MATCH (sv:SpecVersion {spec_id: 'zeimu', version: first.faq_version})
MATCH (r)-[v:IN_VERSION]->(w:SpecVersion) WHERE w.ord > sv.ord AND v.change IN $changed
RETURN f.no AS No, first.faq_version AS 初出, left(f.question, 50) AS 質問, r.req_id AS 対象要件,
       round(a.score, 3) AS 類似度, collect(DISTINCT w.version + ':' + v.change) AS 要件の変更
ORDER BY 類似度 DESC LIMIT 15
```
</details>


## S4 標準仕様書間の依存関係と整合性

**業務上の狙い**: 業務間のデータ連携（データ要件・連携要件）と各業務の標準仕様書を突き合わせ、改定時に調整が要る相手と、仕様書どうしの食い違いを洗い出す。


**S4-1 連携のハブ業務（連携先・連携元の業務数。外部システムを除く）**

| ID | 業務 | 提供先 | 提供連携数 | 受取元 |
|---|---|---|---|---|
| 001 | 住民基本台帳 | 24 | 69 | 9 |
| 010 | 個人住民税 | 16 | 45 | 10 |
| 021 | 生活保護 | 16 | 24 | 13 |
| 032 | 団体内統合宛名 | 15 | 15 | 16 |
| 031 | 住登外者宛名番号管理 | 14 | 29 | 14 |
| 029 | 申請管理 | 14 | 29 | 1 |
| 023 | 介護保険 | 13 | 69 | 12 |
| 036 | 統合収納管理 | 12 | 70 | 13 |
| 024 | 国民健康保険 | 12 | 51 | 11 |
| 025 | 後期高齢者医療 | 10 | 51 | 9 |
| 022 | 障害者福祉 | 9 | 44 | 11 |
| 012 | 固定資産税 | 7 | 29 | 4 |

<details><summary>Cypher</summary>

```cypher
MATCH (b:Business) WHERE NOT b.external
OPTIONAL MATCH (b)-[o:FLOWS]->(x:Business) WHERE NOT x.external AND x <> b
WITH b, count(DISTINCT x) AS 提供先, sum(o.n) AS 提供連携数
OPTIONAL MATCH (y:Business)-[i:FLOWS]->(b) WHERE NOT y.external AND y <> b
RETURN b.biz_id AS ID, b.name AS 業務, 提供先, 提供連携数, count(DISTINCT y) AS 受取元
ORDER BY 提供先 DESC LIMIT 12
```
</details>


**S4-2 仕様書間の依存（データ連携の本数が多い組合せ）**

| 提供側の仕様書 | 受取側の仕様書 | 連携数 |
|---|---|---|
| 税務システム標準仕様書 | 共通機能標準仕様書 | 67 |
| 共通機能標準仕様書 | 税務システム標準仕様書 | 40 |
| 国民健康保険システム標準仕様書 | 共通機能標準仕様書 | 36 |
| 後期高齢支援システム標準仕様書 | 共通機能標準仕様書 | 36 |
| 介護保険システム標準仕様書 | 共通機能標準仕様書 | 36 |
| 子ども・子育て支援システム標準仕様書 | 共通機能標準仕様書 | 35 |
| 共通機能標準仕様書 | 後期高齢支援システム標準仕様書 | 29 |
| 共通機能標準仕様書 | 介護保険システム標準仕様書 | 29 |
| 共通機能標準仕様書 | 子ども・子育て支援システム標準仕様書 | 28 |
| 共通機能標準仕様書 | 国民健康保険システム標準仕様書 | 28 |
| 障害者福祉システム標準仕様書 | 税務システム標準仕様書 | 12 |
| 障害者福祉システム標準仕様書 | 生活保護システム標準仕様書 | 10 |

<details><summary>Cypher</summary>

```cypher
MATCH (s1:Spec)-[:IMPLEMENTS_BIZ]->(:Business)-[f:FLOWS]->(:Business)<-[:IMPLEMENTS_BIZ]-(s2:Spec)
WHERE s1 <> s2
RETURN s1.name AS 提供側の仕様書, s2.name AS 受取側の仕様書, sum(f.n) AS 連携数
ORDER BY 連携数 DESC LIMIT 12
```
</details>


**S4-3 不整合 A: 連携仕様が参照する機能IDが、業務の標準仕様書（最新版）に無い／削除済み**（『標準仕様書関連箇所』の機能IDを 1 件ずつ照合。就学 017・018 は仕様書が無いので対象外）

| 参照先の仕様書 | 仕様書の版 | 状態 | 機能ID数 | 例 |
|---|---|---|---|---|
| 印鑑登録システム標準仕様書 | 3.3 | 機能IDが見つからない | 1 | 0020004 |
| 税務システム標準仕様書 | 6.0 | 最新版で削除済み | 13 | 0108035, 0108036, 0120189, 0120302, 0128015, 0128031 |
| 税務システム標準仕様書 | 6.0 | 機能IDが見つからない | 1 | 0128306 |
| 人口動態調査事務システム標準仕様書 | 3.0 | OK | 6 | 0380002, 0380055, 0380056 |
| 介護保険システム標準仕様書 | 6.0 | OK | 213 | 0230003, 0230004, 0230010 |
| 住民記録システム標準仕様書 | 6.1 | OK | 27 | 0010058, 0010098, 0010106 |
| 健康管理システム標準仕様書 | 5.0 | OK | 61 | 0190007, 0190008, 0190009 |
| 児童手当システム標準仕様書 | 2.0 | OK | 20 | 0270001, 0270002, 0270005 |
| 児童扶養手当システム標準仕様書 | 4.0 | OK | 16 | 0200004, 0200007, 0200008 |
| 共通機能標準仕様書 | 2.8 | OK | 23 | 0290001, 0290011, 0310003 |
| 印鑑登録システム標準仕様書 | 3.3 | OK | 2 | 0020002, 0020034 |
| 国民健康保険システム標準仕様書 | 1.7 | OK | 71 | 0240164, 0240165, 0240168 |
| 国民年金システム標準仕様書 | 1.5 | OK | 7 | 0260027, 0260405, 0260423 |
| 子ども・子育て支援システム標準仕様書 | 2.1 | OK | 22 | 0280001, 0280012, 0280016 |
| 後期高齢支援システム標準仕様書 | 1.4 | OK | 51 | 0250009, 0250015, 0250027 |
| 戸籍情報システム標準仕様書 | 6.0 | OK | 26 | 0030027, 0030033, 0030067 |
| 戸籍附票システム標準仕様書 | 3.1 | OK | 6 | 0040055, 0040130, 0040164 |
| 火葬等許可事務システム標準仕様書 | 3.0 | OK | 3 | 0390052, 0390061, 0390069 |
| 特定健診等システム標準仕様書 | 1.1 | OK | 26 | 0400013, 0400014, 0400035 |
| 生活保護システム標準仕様書 | 2.3 | OK | 61 | 0210435, 0210442, 0210463 |
| 税務システム標準仕様書 | 6.0 | OK | 222 | 0100002, 0100023, 0100024 |
| 選挙人名簿管理システム標準仕様書 | 1.4 | OK | 16 | 0060188, 0060191, 0060259 |
| 障害者福祉システム標準仕様書 | 6.0 | OK | 87 | 0220003, 0220005, 0220018 |



**S4-4 不整合 B: 連携は実装必須（◎）なのに、対応する機能要件は必須ではない**

| 仕様書 | 要件の実装区分 | 要件数 | 例 |
|---|---|---|---|
| 税務システム標準仕様書 | 標準オプション | 21 | 0100033 基本情報管理, 0100042 基本情報管理, 0100041 基本情報管理 |
| 国民健康保険システム標準仕様書 | 標準オプション | 10 | 0240665 8. 異動賦課 / 8.3 特別徴収停止, 0242771 13. 保険料(税)収納 / 13.2 , 0242767 13. 保険料(税)収納 / 13.2  |
| 生活保護システム標準仕様書 | 標準オプション | 9 | 0211923 4. 介護扶助 / 4.1. 介護券の交, 0212035 8. 共通・その他 / 8.1. 他シス, 0212008 1. 生活保護申請・決定(変更等含む)  |
| 介護保険システム標準仕様書 | 標準オプション | 9 | 0231417 1 介護保険共通 / 1.1 他システム, 0230020 1 介護保険共通 / 1.1 他システム, 0230019 1 介護保険共通 / 1.1 他システム |
| 健康管理システム標準仕様書 | 標準オプション | 3 | 0190624 1.健康管理共通 / 1.1.他システム, 0190577 1.健康管理共通 / 1.1.他システム, 0190678 1.健康管理共通 / 1.1.他システム |
| 障害者福祉システム標準仕様書 | 標準オプション | 3 | 0220018 1.障害者福祉共通 / 1.1.他システ, 0220069 1.障害者福祉共通 / 1.1.他システ, 0220071 1.障害者福祉共通 / 1.1.他システ |
| 後期高齢支援システム標準仕様書 | 標準オプション | 3 | 0250181 4.保険料収納 / 4.1.保険料収納共, 0250109 2.被保険者資格 / 2.1.住民情報異, 0250133 3.保険料賦課 / 3.2.暫定賦課 / |
| 介護保険システム標準仕様書 | 実装不可 | 2 | 0230041 1 介護保険共通 / 1.1 他システム, 0230027 1 介護保険共通 / 1.1 他システム |
| 戸籍情報システム標準仕様書 | 標準オプション | 1 | 0030344 6 ファイル更新 / 6.9 行政区画・ |
| 国民年金システム標準仕様書 | 標準オプション | 1 | 0260027 00共通 / 0.4被保険者・受給者情報 |

<details><summary>Cypher</summary>

```cypher
MATCH (k:Link)-[:REALIZES]->(r:Requirement)-[:IN_SPEC]->(s:Spec)
WHERE k.impl_type = '◎' AND r.impl IS NOT NULL AND r.impl <> '実装必須' AND NOT r.deleted
RETURN s.name AS 仕様書, r.impl AS 要件の実装区分, count(DISTINCT r) AS 要件数,
       collect(DISTINCT r.req_id + ' ' + left(r.func_name, 20))[0..3] AS 例
ORDER BY 要件数 DESC
```
</details>


**S4-5 不整合 C: 連携が片側の仕様にしか書かれていない（提供側の Output と受取側の Input の対応なし）**

| 状態 | 連携数 | 例 |
|---|---|---|
| 両側に記載 | 872 | 団体内統合宛名→住民基本台帳 032o002, 戸籍の附票→住民基本台帳 004o008, 介護保険→住民基本台帳 023o001, 戸籍の附票→住民基本台帳 004o009 |
| 受取側のみ | 116 | 申請管理→期日前・不在者投票管理 007i003, 介護保険→個人住民税 023o021, 介護保険→個人住民税 023o021, 介護保険→個人住民税 023o021 |
| 提供側のみ | 14 | 期日前・不在者投票管理→選挙人名簿管理 007o001, 統合収納管理→個人住民税 036o006, 国民健康保険→介護保険 024o018, 国民健康保険→介護保険 024o018 |

<details><summary>Cypher</summary>

```cypher
MATCH (a:Business)-[:SENDS]->(k:Link)-[:TO]->(b:Business)
WHERE NOT a.external AND NOT b.external AND a <> b
WITH a, b, k, [x IN k.declared_by WHERE x STARTS WITH a.biz_id + ':O'] AS outs,
     [x IN k.declared_by WHERE x STARTS WITH b.biz_id + ':I'] AS ins
WITH a, b, k, size(outs) > 0 AS has_out, size(ins) > 0 AS has_in
RETURN CASE WHEN has_out AND has_in THEN '両側に記載' WHEN has_out THEN '提供側のみ' ELSE '受取側のみ' END AS 状態,
       count(*) AS 連携数, collect(a.name + '→' + b.name + ' ' + k.link_id)[0..4] AS 例
ORDER BY 連携数 DESC
```
</details>


**S4-6 不整合 D: 同じ名前のデータ項目なのに、業務によって型・桁数が違う（多い順）**

| 項目 | 業務数 | 定義の種類 | 型と桁数の例 |
|---|---|---|---|
| 生年月日 | 30 | 3 | DATE/10, X/7, X/8 |
| 履歴番号 | 29 | 5 | 9/3, 9/8, 9/5, 9/20, 9/10 |
| 氏名 | 29 | 6 | N/100, N/210, N/200, N/30, N/25 |
| 異動事由 | 28 | 2 | X/2, X/3 |
| 住所_町字 | 27 | 2 | N/120, N/18 |
| 異動年月日 | 26 | 2 | DATE/10, X/8 |
| 異動届出年月日 | 20 | 2 | DATE/10, X/8 |
| 世帯番号 | 20 | 2 | X/15, X/16 |
| 個人番号 | 20 | 2 | X/12, 9/10 |
| 備考 | 18 | 8 | N/20, N/100, N/2000, N/600, N/300 |
| メモ | 17 | 4 | N/2000, N/2500, N/100, N/50 |
| 口座番号 | 15 | 2 | X/10, X/7 |
| 賦課年度 | 15 | 2 | YEAR/4, X/4 |
| 電話番号 | 14 | 3 | X/13, X/15, X/16 |
| 住所 | 13 | 7 | N/400, N/200, N/300, N/128, N/84 |

<details><summary>Cypher</summary>

```cypher
MATCH (i:DataItem)-[:OF_BIZ]->(b:Business)
WITH i.name AS 項目, collect(DISTINCT coalesce(i.type, '') + '/' + coalesce(i.length, '')) AS 型桁,
     collect(DISTINCT b.name) AS 業務
WHERE size(型桁) >= 2 AND size(業務) >= 3
RETURN 項目, size(業務) AS 業務数, size(型桁) AS 定義の種類, 型桁[0..5] AS 型と桁数の例
ORDER BY 業務数 DESC LIMIT 15
```
</details>


2 業務以上に出てくる項目名 3055 件のうち、型・桁数の定義が割れているもの: 433 件


**S4-7 版のずれ: 業務の標準仕様書の最新版と、その業務のデータ要件・連携要件の版**

| 仕様書 | 仕様書の最新版 | データ要件の版 |
|---|---|---|
| 人口動態調査事務システム標準仕様書 | 3.0 | 人口動態調査 1.4 |
| 介護保険システム標準仕様書 | 6.0 | 介護保険 8.2 |
| 住民記録システム標準仕様書 | 6.1 | 住民基本台帳 4.2 |
| 健康管理システム標準仕様書 | 5.0 | 健康管理 7.1 |
| 児童手当システム標準仕様書 | 2.0 | 児童手当 2.6 |
| 児童扶養手当システム標準仕様書 | 4.0 | 児童扶養手当 4.2 |
| 印鑑登録システム標準仕様書 | 3.3 | 印鑑登録 2.5 |
| 国民健康保険システム標準仕様書 | 1.7 | 国民健康保険 8.1 |
| 国民年金システム標準仕様書 | 1.5 | 国民年金 4.2 |
| 子ども・子育て支援システム標準仕様書 | 2.1 | 子ども・子育て支援 4.1 |
| 後期高齢支援システム標準仕様書 | 1.4 | 後期高齢者医療 4.2 |
| 戸籍情報システム標準仕様書 | 6.0 | 戸籍 6.0 |
| 戸籍附票システム標準仕様書 | 3.1 | 戸籍の附票 2.4 |
| 火葬等許可事務システム標準仕様書 | 3.0 | 火葬等許可 1.6 |
| 特定健診等システム標準仕様書 | 1.1 | 特定健診等 2.1 |
| 生活保護システム標準仕様書 | 2.3 | レセプト管理(生活保護) 4.1, 生活保護 6.1 |
| 税務システム標準仕様書 | 6.0 | 滞納管理(税務システム) 11.0, 法人住民税 11.0, 個人住民税 11.0, 収納管理(税務システム) 11.0, 軽自動車税 11.0, 固定資産税 11.0, 地方税(共通) 11.0 |
| 選挙人名簿管理システム標準仕様書 | 1.4 | 選挙(共通) 5.0, 期日前・不在者投票管理 5.0, 当日投票管理 5.0, 選挙人名簿管理 5.0, 在外選挙管理 5.0 |
| 障害者福祉システム標準仕様書 | 6.0 | 障害者福祉 4.2 |

<details><summary>Cypher</summary>

```cypher
MATCH (s:Spec)-[:IMPLEMENTS_BIZ]->(b:Business) WHERE NOT s.common
RETURN s.name AS 仕様書, s.latest AS 仕様書の最新版, collect(DISTINCT b.name + ' ' + coalesce(b.data_req_version, '-')) AS データ要件の版
ORDER BY 仕様書
```
</details>

# Formats of the lists

Every list file is UTF-8 without a byte order mark, comma separated, with LF line ends, a final
newline and a header line. Days are written `YYYY-MM-DD`. Only `merchants.csv`, `codes/*.csv` and
`securities/securities.csv` may use quotes (RFC 4180); every other file holds no quote and no comma
inside a cell. No cell starts with `=`, `+`, `-` or `@`, and none holds a control character.

**Number form** (every `close` and `rate`): digits, then at most nine decimals, never a zero at the
end of the decimals, and above zero. `12.5` is right, `12.50` and `0` are not.

`tools/check_lists.py` checks every rule below and prints one line `<path>:<line>: <code>` per
problem. The codes are: `missing`, `header`, `order`, `row`, `duplicate`, `unknown_key`, `size`,
`checksum`, `stale_index`, `stale_recent`, `stale_view`, `stale_catalog`, `manifest`, `iban`, `email`
and `stale`.

| List | File | Header | Sorted by | Example row (invented) |
|---|---|---|---|---|
| merchants | `merchants/merchants.csv` and `merchants.toml` | `id,name,aliases,pattern,legal_name,lei,wikidata,parent_wikidata,wz2008,osm_tag,mcc,bic,category,tags,sources,checked` | number of `id` | `m1,Example Shop,,example shop,,,,,,,,,groceries_drugstore,,own,2026-11-27` |
| models | `models/models.toml` | `format = 1`, then `[[model]]` tables | as written | a table with `name`, `file_name`, `size`, `address`, `license`, `sha256`, and optionally `parameters` (text, at most 12 characters), `quantization` (text, at most 16) and `context_tokens` (1 to 10 000 000) |
| mcc | `codes/mcc.csv` | `scheme,code,direction,category_key,note` | `code` | `mcc,5411,any,groceries_drugstore,Grocery stores` |
| bank_codes | `codes/iso20022.csv` | the same | `scheme`, `code` | `iso_purpose,SALA,credit,salary,Salary payment` |
| countries | `codes/countries.csv` | `country,region,name` | `country` | `DE,germany,Germany` |
| securities | `securities/securities.csv` | `isin,wkn,name,asset_class,prices,region,symbol,currency,found` | `isin` | `XX0000000000,,Example World Fund,fund,1,world,EXMP.DE,EUR,2026-12-02` |
| rates | `fx/index.csv`, `fx/recent.csv` | built | `currency` | built by `build_views.py` |
| rates_history | `fx/ecb_rates.csv` | `date,currency,rate` | `currency`, `date` | `2026-12-01,USD,1.05` |
| prices | `prices/index.csv`, `prices/recent.csv` | built | `isin` | built by `build_views.py` |
| prices_stock, prices_etf, prices_fund, prices_bond, prices_commodity, prices_derivative | `prices/<class>.csv` | `date,isin,close,currency` | `isin`, `date` | `2026-12-01,XX0000000000,12.5,EUR` |
| templates | `templates/packages/<id>/package.json`, `templates/catalog.json` | n/a | by `manifest.id` | built by `build_views.py` |
| category_keys | `keys/category_keys.csv` | `category_key` | key | `groceries_drugstore` |
| application | `release/latest.toml` | n/a | n/a | `format = 1`, `version = "0.19.0"`, `date = "2026-12-02"` |

## Rules per list

- **merchants**: `merchants.toml` names `schema = 1`, `version`, `sha256`, `rows` and `bytes` of the CSV.
  `id` is `m` and digits and unique; `category` is in `keys/category_keys.csv`; `pattern` is not empty;
  at most 2 MiB and 5000 rows.
- **models**: `format = 1`, at most 20 entries, every field present, `address` starts with `https://`,
  `sha256` is 64 lower case hex digits, no two entries with the same `sha256`.
- **mcc**: `scheme` is `mcc`; `code` is four digits, or a range `NNNN-NNNN` whose first code is not above its
  last; one row covers every code of its range; no code may stand in two rows of the same direction;
  `direction` is `credit`, `debit` or `any`; `category_key` is in the keys file.
- **bank_codes**: `scheme` is `iso_purpose` or `btc`; the triple `scheme,code,direction` is unique.
- **countries**: `country` is two capital letters; `region` is a label of the list below but never `world`
  or `emerging_markets`; `name` has 1 to 60 characters.
- **securities**: `isin` has a valid check digit; `wkn` is empty or six capital letters and digits; `name`
  has 1 to 80 characters; `asset_class` is `stock`, `etf`, `fund`, `bond`, `commodity` or `derivative`;
  `prices` is `1` (the daily run fetches its prices) or `0`; `region` is empty or a label of the list
  below; `symbol` is empty (the daily run finds it), `none` (never look it up), or capital letters,
  digits, `.` or `-`, up to 20 long; `currency` is three capital letters when `symbol` is a symbol, else
  empty; `found` is empty or a day when `symbol` is a symbol, else empty. One row per `isin`, sorted by
  `isin`. The three files of schema 1 (`universe.csv`, `regions.csv`, `symbols.csv`) may not stand
  beside it.
- **rates_history**: units of the currency for one euro; never `EUR`; no day before 2000-01-01 or after
  today; strictly rising per currency.
- **prices**: one currency per `isin`; the `isin` is in the universe with this class; no day before
  2010-01-01 or after today; strictly rising per `isin`.
- **templates**: a package is a JSON object with the keys `format`, `format_version`, `package_sha256`,
  `manifest` and `definitions`; `manifest.id` equals the folder name; the license is `CC0-1.0`.
- **application**: the file is at most 200 bytes with exactly `format`, `version` and `date`.
- **size**: no file of the manifest is larger than 8 388 608 bytes.
- **personal data**: no file holds an IBAN with a valid check sum or an e-mail address.

Region labels: `world`, `north_america`, `europe`, `emerging_markets`, `asia_pacific`, `latin_america`,
`middle_east_africa`, `germany`, `united_states`, `united_kingdom`, `switzerland`, `japan`, `china`, `other`.

## Built files

`prices/index.csv`, `prices/recent.csv`, `fx/index.csv`, `fx/recent.csv`, `view/closes_wide.csv` and
`templates/catalog.json` are written by `tools/build_views.py`. Each must equal a fresh build, byte for
byte, or the checker reports it. `recent.csv` holds the last 45 days of its data. `manifest.toml` is
written only by `tools/build_manifest.py` (in a workflow), after every check passed: it holds one entry per
list with a version and the SHA-256 and size of each file.

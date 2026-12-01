//! Read-only: prints Phoenix perpetuals order books and market state, decoded from Solana
//! accounts, as JSON. No wallet, keys, transactions or Phoenix API.
//!
//! Usage: phoenix-reader SOL BTC ETH
//! Set SOLANA_RPC_URL to use an RPC server other than the public one.
use base64::{engine::general_purpose::STANDARD, Engine};
use phoenix_rise_accounts::owned::{
    GlobalConfiguration, Orderbook, PerpAssetMapOwned, Spline, SplineCollection, SplineRiskCapacity,
};
use phoenix_rise_accounts::pda::derive_spline_collection_address;
use phoenix_rise_math::FundingCalculator;
use serde_json::{json, Value};
use solana_pubkey::{pubkey, Pubkey};
use std::collections::BTreeMap;
use std::error::Error;

const PROGRAM: Pubkey = pubkey!("EtrnLzgbS7nMMy5fbD42kXiUzGg8XQzJ972Xtk1cjWih");
const GLOBAL_CONFIG: Pubkey = pubkey!("2zskx2iyCvb6Stg7RBZkt1f6MrF4dpYtMG3yMvKwqtUZ");
const PUBLIC_RPC: &str = "https://api.mainnet-beta.solana.com";

/// price in ticks -> (resting order lots, spline lots)
type Levels = BTreeMap<u64, (u64, u64)>;

/// Accounts saved earlier as {"slot": N, "accounts": {"<address>": "<base64>"}}, so the same
/// bytes can be decoded by another program. Set PHOENIX_ACCOUNTS_FILE to use one.
fn fetch_saved(path: &str, keys: &[Pubkey]) -> Result<(u64, Vec<Vec<u8>>), Box<dyn Error>> {
    let saved: Value = serde_json::from_str(&std::fs::read_to_string(path)?)?;
    let slot = saved["slot"].as_u64().ok_or("saved file has no slot")?;
    let mut accounts = Vec::new();
    for key in keys {
        let data = saved["accounts"][key.to_string()]
            .as_str()
            .ok_or_else(|| format!("saved file has no account {key}"))?;
        accounts.push(STANDARD.decode(data)?);
    }
    Ok((slot, accounts))
}

/// One getMultipleAccounts call, so all returned accounts come from the same slot.
fn fetch(url: &str, keys: &[Pubkey]) -> Result<(u64, Vec<Vec<u8>>), Box<dyn Error>> {
    if let Ok(path) = std::env::var("PHOENIX_ACCOUNTS_FILE") {
        return fetch_saved(&path, keys);
    }
    let names: Vec<String> = keys.iter().map(|k| k.to_string()).collect();
    let body = json!({"jsonrpc": "2.0", "id": 1, "method": "getMultipleAccounts",
        "params": [names, {"encoding": "base64", "commitment": "confirmed"}]});
    let reply: Value = ureq::post(url)
        .timeout(std::time::Duration::from_secs(20))
        .send_json(body)?
        .into_json()?;
    let result = reply.get("result").ok_or_else(|| format!("RPC error: {reply}"))?;
    let slot = result["context"]["slot"].as_u64().ok_or("no slot in RPC reply")?;
    let values = result["value"].as_array().ok_or("no accounts in RPC reply")?;
    if values.len() != keys.len() {
        return Err("RPC returned the wrong number of accounts".into());
    }
    let mut accounts = Vec::new();
    for (key, account) in keys.iter().zip(values) {
        if account["owner"].as_str() != Some(&PROGRAM.to_string()) {
            return Err(format!("account {key} is missing or not owned by Phoenix").into());
        }
        let data = account["data"][0].as_str().ok_or("account has no data")?;
        accounts.push(STANDARD.decode(data)?);
    }
    Ok((slot, accounts))
}

/// Add each spline's unfilled, unexpired size to the levels of one side.
///
/// Trader risk limits are NOT applied (capacity is unlimited), so this is an upper bound.
fn add_splines<'a>(
    levels: &mut Levels,
    splines: impl Iterator<Item = &'a Spline>,
    slot: u64,
    is_bid: bool,
) {
    for spline in splines {
        let live = spline.liquidity_at_slot_with_capacity(slot, SplineRiskCapacity::unlimited());
        for region in if is_bid { live.bid_regions } else { live.ask_regions } {
            let start = region.start_price_ticks.as_inner();
            let ticks = region.end_price_ticks.as_inner().saturating_sub(start);
            if ticks == 0 {
                continue;
            }
            let per_tick = region.available_size_lots().as_inner() / ticks;
            // The SDK gives bid regions as (start, end] and ask regions as [start, end).
            let first = if is_bid { start + 1 } else { start };
            for price in first..first + ticks {
                levels.entry(price).or_default().1 += per_tick;
            }
        }
    }
}

fn main() -> Result<(), Box<dyn Error>> {
    let symbols: Vec<String> = std::env::args().skip(1).collect();
    if symbols.is_empty() {
        return Err("usage: phoenix-reader SYMBOL [SYMBOL ...]".into());
    }
    let url = std::env::var("SOLANA_RPC_URL").unwrap_or_else(|_| PUBLIC_RPC.into());
    let config = GlobalConfiguration::try_from_account_bytes(&fetch(&url, &[GLOBAL_CONFIG])?.1[0])?;
    let map_key = Pubkey::new_from_array(config.perp_asset_map_key.to_bytes());
    let map = PerpAssetMapOwned::try_from_account_bytes(&fetch(&url, &[map_key])?.1[0])?;
    let quote_lot_usd = 10f64.powi(-i32::from(config.quote_decimals));

    let mut markets = Vec::new();
    for symbol in symbols {
        let meta = map.get_by_symbol(&symbol).ok_or_else(|| format!("unknown symbol {symbol}"))?;
        let market = Pubkey::new_from_array(meta.static_market_params.market_account.to_bytes());
        let spline_key = derive_spline_collection_address(&PROGRAM, &market);
        let (slot, data) = fetch(&url, &[market, spline_key])?;
        let book = Orderbook::try_from_account_bytes(&data[0])?;
        let splines = SplineCollection::try_from_account_bytes(&data[1])?;
        let base_units_per_lot = 10f64.powi(-i32::from(book.header.base_lots_decimals));
        let usd_per_tick = book.header.tick_size_in_quote_lots_per_base_lot as f64 * quote_lot_usd
            / base_units_per_lot;

        let mut sides = Vec::new();
        for (is_bid, orders) in [(true, &book.bids), (false, &book.asks)] {
            let mut levels = Levels::new();
            for entry in orders.iter() {
                if entry.order.last_valid_slot.is_some_and(|last| last < slot) {
                    continue; // expired order still stored in the account
                }
                levels.entry(entry.order_id.price_in_ticks.as_inner()).or_default().0 +=
                    entry.order.num_base_lots_remaining;
            }
            add_splines(&mut levels, splines.enabled_splines(), slot, is_bid);
            // [price USD, resting quantity, spline quantity], best price first
            let mut rows: Vec<Value> = levels
                .iter()
                .filter(|(_, (resting, spline))| resting + spline > 0)
                .map(|(ticks, (resting, spline))| {
                    json!([
                        *ticks as f64 * usd_per_tick,
                        *resting as f64 * base_units_per_lot,
                        *spline as f64 * base_units_per_lot
                    ])
                })
                .collect();
            if is_bid {
                rows.reverse();
            }
            sides.push(rows);
        }
        let asks = sides.pop().ok_or("no ask side")?;
        let bids = sides.pop().ok_or("no bid side")?;
        // Funding that Phoenix's own calculator projects for the current hour, as USD per base
        // unit: with a mark price of 100 its percentage output equals the USD amount. The index
        // price (which only scales the clamp band) is the middle of the best bid and ask.
        let index_price = (bids[0][0].as_f64().unwrap_or(0.0) + asks[0][0].as_f64().unwrap_or(0.0)) / 2.0;
        let f = &meta.funding_accumulator;
        let projected = FundingCalculator::new(
            book.header.base_lots_decimals,
            f.funding_period_seconds,
            f.funding_interval_seconds,
            f.max_funding_rate,
            f.funding_clamp_center,
            f.funding_clamp_band_radius,
            f.funding_divisor,
        )
        .projected_rate_percentage(
            false,
            f.acc,
            f.funding_remainder,
            f.last_diff,
            f.start_interval_timestamp,
            f.last_funding_update_timestamp,
            None,
            100.0,
            index_price,
        );
        markets.push(json!({
            "symbol": symbol,
            "slot": slot,
            "bids": bids,
            "asks": asks,
            "taker_fee_micro": book.header.default_taker_fee_micro,
            "quote_lot_usd": quote_lot_usd,
            "base_units_per_lot": base_units_per_lot,
            "funding": meta.funding_accumulator,
            "index_price": index_price,
            "projected_usd_per_unit": projected,
        }));
    }
    println!("{}", Value::Array(markets));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use phoenix_rise_accounts::owned::{SequenceNumber, TickRegion};
    use phoenix_rise_math::quantities::{BaseLots, BaseLotsPerTick, BasisPoints, Ticks};

    /// The example on https://docs.phoenix.trade/phoenix/matching-engine/spline-liquidity:
    /// mid 100, bid and ask regions [1, 3), density 5.
    fn docs_spline() -> Spline {
        let region = TickRegion {
            start_offset: Ticks::new(1),
            end_offset: Ticks::new(3),
            density: BaseLotsPerTick::new(5),
            top_level_hidden_take_size: BaseLotsPerTick::new(0),
            total_size: BaseLots::new(10),
            filled_size: BaseLots::new(0),
            hidden_filled_size: BaseLots::new(0),
            lifespan: u64::MAX,
        };
        Spline {
            trader: Default::default(),
            is_active: true,
            mid_price: Ticks::new(100),
            bid_base_width: Ticks::new(0),
            ask_base_width: Ticks::new(0),
            sequence_number: SequenceNumber { sequence_number: 0, last_update_slot: 0 },
            user_update_slot: 0,
            bid_offset: 0,
            ask_offset: 0,
            bid_filled_amount: BaseLots::new(0),
            ask_filled_amount: BaseLots::new(0),
            bid_num_regions: 1,
            ask_num_regions: 1,
            bid_regions: vec![region],
            ask_regions: vec![region],
            user_price_sequence_number: 0,
            user_parameter_sequence_number: 0,
            flags: 0,
            leverage_decrease_in_bps: BasisPoints::new(0),
            max_position_size_long: BaseLots::new(0),
            max_position_size_short: BaseLots::new(0),
            has_max_position_size: false,
        }
    }

    fn levels_for(spline: &Spline, is_bid: bool) -> Vec<(u64, u64)> {
        let mut levels = Levels::new();
        add_splines(&mut levels, std::iter::once(spline), 1, is_bid);
        levels.into_iter().map(|(price, (_, lots))| (price, lots)).collect()
    }

    #[test]
    fn bid_levels_match_the_docs_example() {
        assert_eq!(levels_for(&docs_spline(), true), vec![(98, 5), (99, 5)]);
    }

    #[test]
    fn ask_levels_match_the_docs_example() {
        assert_eq!(levels_for(&docs_spline(), false), vec![(101, 5), (102, 5)]);
    }

    #[test]
    fn filled_size_is_removed_from_the_best_price_first() {
        let mut spline = docs_spline();
        spline.bid_regions[0].filled_size = BaseLots::new(7);
        assert_eq!(levels_for(&spline, true), vec![(98, 3)]);
    }
}

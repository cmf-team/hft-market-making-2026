#pragma once
#include <vector>
#include <string>
#include <algorithm>
#include <cmath>
#include <iostream>
#include <limits>
#include "csv_fast.hpp"
#include "backtester.hpp"

namespace mm {

struct Trade {
    int64_t ts;
    double  price;
    double  amount;
    bool    is_buy;
};

inline MarketData load_lob(const std::string& path, int n_levels = 25) {
    using namespace csv;
    Mmap m(path);
    const char* p   = m.data();
    const char* end = p + m.size();

    auto [hdr, body] = parse_header(p, end);

    auto col = [&](const std::string& name) -> int {
        auto it = hdr.find(name);
        if (it == hdr.end()) throw std::runtime_error("column not found: " + name);
        return it->second;
    };

    const int c_local_ts = col("local_timestamp");
    const int c_bid0_p   = col("bids[0].price");
    const int c_ask0_p   = col("asks[0].price");


    std::vector<int> bid_amount_cols(n_levels), ask_amount_cols(n_levels);
    for (int i = 0; i < n_levels; ++i) {
        bid_amount_cols[i] = col("bids[" + std::to_string(i) + "].amount");
        ask_amount_cols[i] = col("asks[" + std::to_string(i) + "].amount");
    }
    const int total_cols = static_cast<int>(hdr.size());

    MarketData md;
    md.ts.reserve(1u << 20);
    md.bid.reserve(1u << 20); md.ask.reserve(1u << 20);
    md.bid_size.reserve(1u << 20); md.ask_size.reserve(1u << 20);

    std::vector<double> row(static_cast<size_t>(total_cols));

    p = body;
    while (p < end) {
        for (int c = 0; c < total_cols; ++c) {
            double v = std::numeric_limits<double>::quiet_NaN();
            p = parse_double(p, end, v);
            row[static_cast<size_t>(c)] = v;

            while (p < end && *p != ',' && *p != '\n' && *p != '\r') ++p;
            if (p < end && *p == ',') ++p;
            else if (p < end && (*p == '\n' || *p == '\r')) {
                while (p < end && (*p == '\n' || *p == '\r')) ++p;
                break;
            }
        }

        const double bid = row[c_bid0_p];
        const double ask = row[c_ask0_p];
        if (std::isnan(bid) || std::isnan(ask) || ask <= bid) continue;


        double bs = 0.0, as = 0.0;
        for (int i = 0; i < n_levels; ++i) {
            bs += row[bid_amount_cols[i]];
            as += row[ask_amount_cols[i]];
        }

        md.ts.push_back(static_cast<int64_t>(row[c_local_ts]));
        md.bid.push_back(bid); md.ask.push_back(ask);
        md.bid_size.push_back(bs); md.ask_size.push_back(as);
    }

    md.max_buy_trade.assign(md.size(), std::numeric_limits<double>::quiet_NaN());
    md.min_sell_trade.assign(md.size(), std::numeric_limits<double>::quiet_NaN());
    return md;
}

inline std::vector<Trade> load_trades(const std::string& path) {
    using namespace csv;
    Mmap m(path);
    const char* p   = m.data();
    const char* end = p + m.size();

    auto [hdr, body] = parse_header(p, end);
    auto col = [&](const std::string& name) {
        auto it = hdr.find(name);
        if (it == hdr.end()) throw std::runtime_error("column not found: " + name);
        return it->second;
    };
    const int c_ts    = col("local_timestamp");
    const int c_side  = col("side");
    const int c_price = col("price");
    const int c_amt   = col("amount");
    const int total_cols = static_cast<int>(hdr.size());

    std::vector<Trade> out;
    out.reserve(1u << 22);

    p = body;
    while (p < end) {
        Trade tr{};
        int c = 0;
        while (p < end && *p != '\n' && *p != '\r' && c < total_cols) {
            const char* s = p;
            while (p < end && *p != ',' && *p != '\n' && *p != '\r') ++p;
            std::string_view sv{s, static_cast<size_t>(p - s)};

            if      (c == c_ts)    { int64_t v = 0; parse_int64(sv.data(), sv.data()+sv.size(), v); tr.ts = v; }
            else if (c == c_side)  {
                if (sv.size() > 0) { char f = sv[0]; tr.is_buy = (f == 'b' || f == 'B' || f == '1'); }
            }
            else if (c == c_price) { double v=0; parse_double(sv.data(), sv.data()+sv.size(), v); tr.price = v; }
            else if (c == c_amt)   { double v=0; parse_double(sv.data(), sv.data()+sv.size(), v); tr.amount = v; }

            if (p < end && *p == ',') { ++p; ++c; }
            else break;
        }
        while (p < end && (*p == '\n' || *p == '\r')) ++p;
        out.push_back(tr);
    }
    std::sort(out.begin(), out.end(), [](const Trade& a, const Trade& b){ return a.ts < b.ts; });
    return out;
}

inline void align_trades_to_lob(MarketData& md, std::vector<Trade>& trades) {
    if (md.ts.empty() || trades.empty()) return;

    int64_t t_lob = md.ts.front();
    int64_t t_tr  = trades.front().ts;
    if (t_lob > 0 && t_tr > 0) {
        if (t_lob / 100 > t_tr) {
            int64_t mult = 1; while (t_lob / mult > t_tr) mult *= 10;
            for (auto& tr : trades) tr.ts *= mult;
        } else if (t_tr / 100 > t_lob) {
            int64_t div = 1; while (t_tr / div > t_lob) div *= 10;
            for (auto& tr : trades) tr.ts /= div;
        }
    }

    const auto& lob_ts = md.ts;
    for (const auto& tr : trades) {
        auto it = std::lower_bound(lob_ts.begin(), lob_ts.end(), tr.ts);
        if (it == lob_ts.end()) continue;
        const size_t idx = static_cast<size_t>(it - lob_ts.begin());

        if (tr.is_buy) {
            double& cur = md.max_buy_trade[idx];
            if (std::isnan(cur) || tr.price > cur) cur = tr.price;
        } else {
            double& cur = md.min_sell_trade[idx];
            if (std::isnan(cur) || tr.price < cur) cur = tr.price;
        }
    }
}

} // namespace mm
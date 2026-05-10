#pragma once

#include "common/BasicTypes.hpp"

#include <algorithm>
#include <array>
#include <variant>

namespace cmf {

inline constexpr std::size_t kBookDepth = 5;

struct BookLevel {
    Price price = 0.0;
    Quantity size = 0.0;
};

struct BookSnap {
    NanoTime timestamp = 0;
    std::array<BookLevel, kBookDepth> bids{};
    std::array<BookLevel, kBookDepth> asks{};

    Price mid() const noexcept { return (bids[0].price + asks[0].price) * 0.5; }
    Price spread() const noexcept { return asks[0].price - bids[0].price; }

    // Stoikov (2018): weighted by opposite-side volume
    Price microprice(std::size_t depth = kBookDepth) const noexcept {
        depth = std::min(depth, kBookDepth);
        double bid_vol = 0.0, ask_vol = 0.0;
        for (std::size_t i = 0; i < depth; ++i) {
            bid_vol += bids[i].size;
            ask_vol += asks[i].size;
        }
        double total = bid_vol + ask_vol;
        if (total < 1e-12) return mid();
        return (asks[0].price * bid_vol + bids[0].price * ask_vol) / total;
    }

    // [-1, 1]: positive = more bid-side liquidity
    double imbalance(std::size_t depth = 1) const noexcept {
        depth = std::min(depth, kBookDepth);
        double bid_sz = 0.0, ask_sz = 0.0;
        for (std::size_t i = 0; i < depth; ++i) {
            bid_sz += bids[i].size;
            ask_sz += asks[i].size;
        }
        double total = bid_sz + ask_sz;
        return total > 1e-12 ? (bid_sz - ask_sz) / total : 0.0;
    }
};

struct Trade {
    NanoTime timestamp = 0;
    Side side = Side::None;
    Price price = 0.0;
    Quantity size = 0.0;
};

using MarketEvent = std::variant<BookSnap, Trade>;

} // namespace cmf

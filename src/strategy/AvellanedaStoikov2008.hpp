#pragma once

#include "strategy/Strategy.hpp"

#include <deque>

namespace cmf {

struct AS2008Params {
    double gamma = 0.1;              // risk aversion
    double horizon_seconds = 3600.0; // rolling T for variance term
    double k = 1.5;                  // market-impact / spread shape
    Quantity quote_size = 1000.0;
    NanoTime requote_interval_ns = 500'000'000; // 500 ms
    std::size_t sigma_window = 200;             // rolling mid-price samples for vol
    Quantity inventory_clip = 50'000.0;         // hard position limit
    double tick_size = 0.01;
};

class AvellanedaStoikov2008 : public IStrategy {
public:
    explicit AvellanedaStoikov2008(AS2008Params params = {}) : params_(params) {}

    std::vector<Action> onEvent(const MarketEvent& event) override;
    void onFill(const Fill& fill) override;

protected:
    AS2008Params params_;
    double inventory_ = 0.0;
    NanoTime last_requote_ns_ = 0;
    std::deque<double> mid_history_;

    // Returns {bid_price, ask_price}; overridden by the Micro variant
    virtual std::pair<Price, Price> computeQuotes(const BookSnap& book);

    // Cancels existing quotes and places new ones; overridden by Micro for sized skew
    virtual std::vector<Action> buildQuotes(const BookSnap& book, NanoTime ts);

    double sigma() const noexcept;
    Price roundToTick(Price price) const noexcept;
};

} // namespace cmf

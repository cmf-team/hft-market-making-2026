#pragma once

#include "common/MarketData.hpp"
#include "common/Order.hpp"
#include "strategy/Strategy.hpp"

#include <optional>
#include <span>
#include <unordered_map>

namespace cmf {

struct EngineConfig {
    NanoTime placement_latency_ns = 1'000'000; // 1 ms
    NanoTime cancel_latency_ns = 500'000;       // 500 µs
    double fee_rate = -0.00015;                 // -1.5 bps maker rebate
    bool allow_partial_fills = true;
};

struct BacktestResult {
    std::size_t total_events = 0;
    std::size_t total_orders = 0;
    std::size_t total_fills = 0;
    std::size_t total_cancels = 0;
    double cash = 0.0;
    double inventory = 0.0;
    double turnover = 0.0;
    double mtm_pnl = 0.0;
    double last_mid = 0.0;
};

class Engine {
public:
    explicit Engine(EngineConfig cfg = {}) noexcept : cfg_(cfg) {}

    BacktestResult run(IStrategy& strategy, std::span<const MarketEvent> events);

private:
    EngineConfig cfg_;
    std::unordered_map<OrderId, Order> orders_;
    OrderId next_id_ = 1;
    double cash_ = 0.0;
    double inventory_ = 0.0;
    double turnover_ = 0.0;
    std::size_t fills_count_ = 0;
    std::size_t cancels_count_ = 0;
    std::size_t orders_count_ = 0;
    std::optional<BookSnap> last_book_;

    void applyActions(const std::vector<Action>& actions, NanoTime ts, IStrategy& strategy);
    void matchTrade(const Trade& trade, IStrategy& strategy);
    void activatePendingOrders(NanoTime ts);
    void doPlaceOrder(const PlaceOrder& req, NanoTime ts);
    void doCancelOrder(OrderId id);
    void doCancelAll();

    // Returns visible quantity at the given price level (queue ahead of us)
    double visibleAheadOf(Side order_side, Price price) const noexcept;
};

} // namespace cmf

#include "engine/Engine.hpp"

#include <algorithm>
#include <cmath>

namespace cmf {

BacktestResult Engine::run(IStrategy& strategy, std::span<const MarketEvent> events) {
    cash_ = 0.0;
    inventory_ = 0.0;
    turnover_ = 0.0;
    fills_count_ = 0;
    cancels_count_ = 0;
    orders_count_ = 0;
    next_id_ = 1;
    orders_.clear();
    last_book_.reset();

    for (const auto& event : events) {
        NanoTime ts = std::visit([](const auto& e) { return e.timestamp; }, event);
        activatePendingOrders(ts);

        if (const auto* book = std::get_if<BookSnap>(&event)) {
            last_book_ = *book;
        } else if (const auto* trade = std::get_if<Trade>(&event)) {
            matchTrade(*trade, strategy);
        }

        auto actions = strategy.onEvent(event);
        applyActions(actions, ts, strategy);
    }

    BacktestResult result;
    result.total_events = events.size();
    result.total_orders = orders_count_;
    result.total_fills = fills_count_;
    result.total_cancels = cancels_count_;
    result.cash = cash_;
    result.inventory = inventory_;
    result.turnover = turnover_;
    result.last_mid = last_book_ ? last_book_->mid() : 0.0;
    result.mtm_pnl = cash_ + inventory_ * result.last_mid;
    return result;
}

void Engine::activatePendingOrders(NanoTime ts) {
    for (auto& [id, order] : orders_) {
        if (order.state == OrderState::Pending && ts >= order.live_at)
            order.state = OrderState::Live;
    }
}

void Engine::matchTrade(const Trade& trade, IStrategy& strategy) {
    // Aggressor buys  -> hits book ASK -> can fill our ASK (Sell) orders
    // Aggressor sells -> hits book BID -> can fill our BID (Buy)  orders
    Side fill_side = (trade.side == Side::Buy) ? Side::Sell : Side::Buy;

    for (auto& [id, order] : orders_) {
        if (order.state != OrderState::Live) continue;
        if (order.side != fill_side) continue;

        bool price_ok = (fill_side == Side::Sell) ? (order.price <= trade.price)
                                                   : (order.price >= trade.price);
        if (!price_ok) continue;

        double ahead = visibleAheadOf(order.side, order.price);
        double fill_qty = std::max(0.0, std::min(order.remaining, trade.size - ahead));
        if (fill_qty < 1e-12) continue;

        double sign = (order.side == Side::Buy) ? 1.0 : -1.0;
        double fee = fill_qty * order.price * cfg_.fee_rate;

        cash_ -= sign * fill_qty * order.price;
        cash_ += fee;
        inventory_ += sign * fill_qty;
        turnover_ += fill_qty * order.price;
        order.remaining -= fill_qty;
        if (order.remaining < 1e-12)
            order.state = OrderState::Filled;

        ++fills_count_;
        strategy.onFill(Fill{id, trade.timestamp, order.side, order.price, fill_qty, fee});
    }
}

double Engine::visibleAheadOf(Side order_side, Price price) const noexcept {
    if (!last_book_) return 0.0;
    const auto& levels = (order_side == Side::Buy) ? last_book_->bids : last_book_->asks;
    for (const auto& level : levels) {
        if (std::abs(level.price - price) < 1e-9) return level.size;
    }
    return 0.0;
}

void Engine::applyActions(const std::vector<Action>& actions, NanoTime ts,
                          [[maybe_unused]] IStrategy& strategy) {
    for (const auto& action : actions) {
        std::visit(
            [&](const auto& a) {
                using T = std::decay_t<decltype(a)>;
                if constexpr (std::is_same_v<T, PlaceOrder>)
                    doPlaceOrder(a, ts);
                else if constexpr (std::is_same_v<T, CancelOrder>)
                    doCancelOrder(a.order_id);
                else if constexpr (std::is_same_v<T, CancelAll>)
                    doCancelAll();
            },
            action);
    }
}

void Engine::doPlaceOrder(const PlaceOrder& req, NanoTime ts) {
    OrderId id = next_id_++;
    orders_.emplace(id,
                    Order{id, ts, ts + cfg_.placement_latency_ns, req.side, req.price, req.size,
                          req.size, OrderState::Pending});
    ++orders_count_;
}

void Engine::doCancelOrder(OrderId id) {
    auto it = orders_.find(id);
    if (it == orders_.end()) return;
    auto& s = it->second.state;
    if (s == OrderState::Live || s == OrderState::Pending) {
        s = OrderState::Cancelled;
        ++cancels_count_;
    }
}

void Engine::doCancelAll() {
    for (auto& [id, order] : orders_) {
        auto& s = order.state;
        if (s == OrderState::Live || s == OrderState::Pending) {
            s = OrderState::Cancelled;
            ++cancels_count_;
        }
    }
}

} // namespace cmf

// Tests for the backtesting engine (matching logic, latency, queue priority)

#include "common/MarketData.hpp"
#include "common/Order.hpp"
#include "engine/Engine.hpp"
#include "strategy/Strategy.hpp"

#include "catch2/catch_all.hpp"

#include <vector>

using namespace cmf;

// Minimal strategy: places a fixed bid + ask on the very first book event, then does nothing
class FixedQuoteStrategy : public IStrategy {
public:
    explicit FixedQuoteStrategy(Price bid, Price ask, Quantity sz = 100.0)
        : bid_(bid), ask_(ask), sz_(sz) {}

    std::vector<Action> onEvent(const MarketEvent& event) override {
        const auto* book = std::get_if<BookSnap>(&event);
        if (book && !quoted_) {
            quoted_ = true;
            return {PlaceOrder{Side::Buy, bid_, sz_}, PlaceOrder{Side::Sell, ask_, sz_}};
        }
        return {};
    }

    void onFill(const Fill& fill) override { fills.push_back(fill); }

    std::vector<Fill> fills;

private:
    Price bid_, ask_;
    Quantity sz_;
    bool quoted_ = false;
};

// Strategy that places a bid on first book, then cancels everything on the second
class PlaceThenCancelStrategy : public IStrategy {
public:
    std::vector<Action> onEvent(const MarketEvent& event) override {
        const auto* book = std::get_if<BookSnap>(&event);
        if (!book) return {};
        if (!quoted_) {
            quoted_ = true;
            return {PlaceOrder{Side::Buy, 99.0, 100.0}};
        }
        return {CancelAll{}};
    }
    void onFill(const Fill&) override {}

private:
    bool quoted_ = false;
};

static BookSnap makeBook(NanoTime ts, Price bid = 99.0, Price ask = 101.0) {
    BookSnap b;
    b.timestamp = ts;
    b.bids[0] = {bid, 1000.0};
    b.asks[0] = {ask, 1000.0};
    return b;
}

TEST_CASE("Engine - bid fills on sell aggressor trade", "[Engine]") {
    EngineConfig cfg;
    cfg.placement_latency_ns = 0;
    FixedQuoteStrategy strat(99.0, 101.0);

    std::vector<MarketEvent> events = {
        makeBook(1'000'000),
        Trade{2'000'000, Side::Sell, 99.0, 200.0},
    };

    auto r = Engine(cfg).run(strat, events);

    REQUIRE(strat.fills.size() == 1);
    REQUIRE(strat.fills[0].side == Side::Buy);
    REQUIRE(strat.fills[0].size == Catch::Approx(100.0));
    REQUIRE(r.inventory == Catch::Approx(100.0));
    REQUIRE(r.total_fills == 1);
}

TEST_CASE("Engine - ask fills on buy aggressor trade", "[Engine]") {
    EngineConfig cfg;
    cfg.placement_latency_ns = 0;
    FixedQuoteStrategy strat(99.0, 101.0);

    std::vector<MarketEvent> events = {
        makeBook(1'000'000),
        Trade{2'000'000, Side::Buy, 101.0, 200.0},
    };

    auto r = Engine(cfg).run(strat, events);

    REQUIRE(strat.fills.size() == 1);
    REQUIRE(strat.fills[0].side == Side::Sell);
    REQUIRE(r.inventory == Catch::Approx(-100.0));
}

TEST_CASE("Engine - placement latency blocks early fill", "[Engine]") {
    EngineConfig cfg;
    cfg.placement_latency_ns = 5'000'000; // 5 ms
    FixedQuoteStrategy strat(99.0, 101.0);

    std::vector<MarketEvent> events = {
        makeBook(1'000'000),
        Trade{2'000'000, Side::Sell, 99.0, 200.0}, // only 1 ms later -> order still Pending
    };

    auto r = Engine(cfg).run(strat, events);
    REQUIRE(strat.fills.empty());
    REQUIRE(r.inventory == Catch::Approx(0.0));
}

TEST_CASE("Engine - queue priority reduces fill", "[Engine]") {
    EngineConfig cfg;
    cfg.placement_latency_ns = 0;
    FixedQuoteStrategy strat(99.0, 101.0);

    BookSnap book = makeBook(1'000'000);
    book.bids[0] = {99.0, 1000.0}; // 1000 units ahead of our 100-unit order

    std::vector<MarketEvent> events = {
        book,
        Trade{2'000'000, Side::Sell, 99.0, 800.0}, // trade size < visible queue
    };

    auto r = Engine(cfg).run(strat, events);
    REQUIRE(strat.fills.empty());
    REQUIRE(r.inventory == Catch::Approx(0.0));
}

TEST_CASE("Engine - cancel removes order before trade", "[Engine]") {
    EngineConfig cfg;
    cfg.placement_latency_ns = 0;
    PlaceThenCancelStrategy strat;

    std::vector<MarketEvent> events = {
        makeBook(1'000'000), // places bid
        makeBook(2'000'000), // cancels all
        Trade{3'000'000, Side::Sell, 99.0, 500.0},
    };

    auto r = Engine(cfg).run(strat, events);
    REQUIRE(r.total_cancels >= 1);
    REQUIRE(r.inventory == Catch::Approx(0.0));
}

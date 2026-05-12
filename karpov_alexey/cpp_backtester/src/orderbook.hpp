#pragma once
#include <optional>
#include <vector>
#include <cstdint>

namespace mm {

enum class Side : uint8_t { Buy, Sell };
enum class ExecModel : uint8_t { Crossing, TradeBased };

struct Order { Side side; double price; double size; uint64_t id; double fill_price = 0.0; bool filled = false; };

class OrderBook {
public:
    explicit OrderBook(ExecModel m = ExecModel::Crossing) noexcept : exec_(m) {}

    inline void update_market(double bid, double ask, std::optional<double> mbt = std::nullopt, std::optional<double> mst = std::nullopt) noexcept {
        best_bid_ = bid; best_ask_ = ask; max_buy_trade_ = mbt; min_sell_trade_ = mst;
    }

    [[nodiscard]] inline double mid() const noexcept { return 0.5 * (best_bid_ + best_ask_); }
    inline void place_bid(double price, double size) noexcept { my_bid_ = Order{Side::Buy, price, size, ++oid_}; }
    inline void place_ask(double price, double size) noexcept { my_ask_ = Order{Side::Sell, price, size, ++oid_}; }
    inline void cancel_all() noexcept { my_bid_.reset(); my_ask_.reset(); }

    [[nodiscard]] std::vector<Order> match() noexcept {
        std::vector<Order> out;
        out.reserve(2);
        if (exec_ == ExecModel::Crossing) match_crossing_(out);
        else                              match_trade_based_(out);
        return out;
    }

private:
    ExecModel exec_;
    double best_bid_ = 0.0, best_ask_ = 0.0;
    std::optional<double> max_buy_trade_, min_sell_trade_;
    std::optional<Order>  my_bid_, my_ask_;
    uint64_t oid_ = 0;

    inline void match_crossing_(std::vector<Order>& out) noexcept {
        if (best_bid_ <= 0.0 || best_ask_ <= 0.0) return;
        if (my_bid_ && best_ask_ <= my_bid_->price) {
            my_bid_->filled = true; my_bid_->fill_price = my_bid_->price; out.push_back(*my_bid_); my_bid_.reset();
        }
        if (my_ask_ && best_bid_ >= my_ask_->price) {
            my_ask_->filled = true; my_ask_->fill_price = my_ask_->price; out.push_back(*my_ask_); my_ask_.reset();
        }
    }

    inline void match_trade_based_(std::vector<Order>& out) noexcept {
        if (my_ask_ && max_buy_trade_ && *max_buy_trade_ >= my_ask_->price) {
            my_ask_->filled = true; my_ask_->fill_price = my_ask_->price; out.push_back(*my_ask_); my_ask_.reset();
        }
        if (my_bid_ && min_sell_trade_ && *min_sell_trade_ <= my_bid_->price) {
            my_bid_->filled = true; my_bid_->fill_price = my_bid_->price; out.push_back(*my_bid_); my_bid_.reset();
        }
    }
};

} // namespace mm
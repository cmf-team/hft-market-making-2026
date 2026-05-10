#pragma once

#include "common/BasicTypes.hpp"

#include <cstdint>
#include <variant>

namespace cmf {

enum class OrderState : uint8_t { Pending, Live, Filled, Cancelled };

struct Order {
    OrderId id = 0;
    NanoTime placed_at = 0;
    NanoTime live_at = 0;
    Side side = Side::None;
    Price price = 0.0;
    Quantity size = 0.0;
    Quantity remaining = 0.0;
    OrderState state = OrderState::Pending;
};

struct Fill {
    OrderId order_id = 0;
    NanoTime timestamp = 0;
    Side side = Side::None;
    Price price = 0.0;
    Quantity size = 0.0;
    double fee = 0.0;
};

struct PlaceOrder {
    Side side;
    Price price;
    Quantity size;
};

struct CancelOrder {
    OrderId order_id;
};

struct CancelAll {};

using Action = std::variant<PlaceOrder, CancelOrder, CancelAll>;

} // namespace cmf

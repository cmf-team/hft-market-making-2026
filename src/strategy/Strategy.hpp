#pragma once

#include "common/MarketData.hpp"
#include "common/Order.hpp"

#include <vector>

namespace cmf {

class IStrategy {
public:
    virtual ~IStrategy() = default;
    virtual std::vector<Action> onEvent(const MarketEvent& event) = 0;
    virtual void onFill(const Fill& fill) = 0;
};

} // namespace cmf

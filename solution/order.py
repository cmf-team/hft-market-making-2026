from enum import Enum
from dataclasses import dataclass

# enum for orderside.
class OrderSide(Enum):
    BUY = "buy"
    SELL = "sell"

# enum for orderstatus.
class OrderStatus(Enum):
    PENDING             = "pending"
    FILLED              = "filled"
    PARTIALLY_FILLED    = "partially_filled"
    CANCELED            = "canceled"

# class order
@dataclass 
class Order:

    # variables.
    id: int
    side: OrderSide
    price: float
    quantity: float
    timestamp: int
    filled_quantity: float = 0.0
    status: OrderStatus = OrderStatus.PENDING

    # getter for remaining qantity.
    @property
    def remaining_quantity(self) -> float:
        """
        Returns the remaining unfilled order quantity.
        """
        return self.quantity - self.filled_quantity
    
    # getter for order active info.
    @property
    def is_active(self) -> bool:
        """
        The order is active if it still can be executed.
        """
        return self.status in {
            OrderStatus.PENDING,
            OrderStatus.PARTIALLY_FILLED
        }
    
    # order info.
    def __repr__(self) -> str:
        return (
            f"Order(id={self.id}, side={self.side.value}, "
            f"price={self.price:.7f}, quantity={self.quantity:.0f}, "
            f"filled={self.filled_quantity:.0f}, "
            f"remaining={self.remaining_quantity:.0f}, "
            f"status={self.status.value})"
        )
    
# class fill.
@dataclass
class Fill:
    order_id: int
    side: OrderSide
    price: float
    quantity: float
    timestamp: int

    # fill info.
    def __repr__(self) -> str:
        return (
            f"Fill(order_id={self.order_id}, side={self.side.value}, "
            f"price={self.price:.7f}, quantity={self.quantity:.0f}, "
            f"timestamp={self.timestamp})"
        )


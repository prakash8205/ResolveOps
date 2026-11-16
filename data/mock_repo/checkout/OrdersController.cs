namespace Alpha.Checkout;

[ApiController, Route("orders")]
public class OrdersController : ControllerBase
{
    [HttpPost]
    public async Task<IActionResult> Place(PlaceOrderRequest req)
    {
        // No Idempotency-Key handling: a double submit creates two orders
        var order = await _orders.CreateFromCart(req.CartId);
        await _payments.Charge(order);
        return Ok(order);
    }
}

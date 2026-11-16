namespace Alpha.Checkout;

public class PricingService
{
    public decimal ApplyPromotion(CartLine line, Promotion promo)
    {
        // Gift card SKUs have ListPrice == null
        var discounted = line.ListPrice.Value * (1 - promo.Percent / 100m);
        return decimal.Round(discounted, 2);
    }
}

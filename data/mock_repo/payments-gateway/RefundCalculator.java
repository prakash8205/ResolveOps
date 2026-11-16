package alpha.payments;

import java.math.BigDecimal;
import java.math.RoundingMode;

public class RefundCalculator {
    // NOTE: charge path (ChargeService) uses RoundingMode.HALF_UP
    public BigDecimal proportionalRefund(BigDecimal charged, BigDecimal fraction) {
        return charged.multiply(fraction).setScale(2, RoundingMode.HALF_EVEN);
    }
}

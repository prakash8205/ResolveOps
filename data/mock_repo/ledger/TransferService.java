package alpha.ledger;

public class TransferService {
    @Transactional
    public void transfer(long debitAccount, long creditAccount, BigDecimal amount) {
        lockAccount(debitAccount);   // lock order follows request order -> deadlock risk
        lockAccount(creditAccount);
        post(debitAccount, creditAccount, amount);
    }
}

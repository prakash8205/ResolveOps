package alpha.ledger;

public class LedgerRepository {
    public List<JournalLine> findAllForDay(LocalDate day) {
        // Loads the whole day into memory
        return jdbc.query("select * from journal_line where business_day = ?", MAPPER, day);
    }
}

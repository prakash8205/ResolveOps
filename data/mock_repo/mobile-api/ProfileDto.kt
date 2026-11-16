data class ProfileDto(
    val userId: String,
    val displayName: String,
    val preferredLanguage: String   // NEW in 5.10.0, non-null; legacy users have NULL in DB
)

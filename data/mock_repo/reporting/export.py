def export_csv(request):
    rows = run_report(request.range)          # synchronous; 60 s gateway timeout applies
    return csv_response(rows)

from googleapiclient.errors import HttpError


class SearchError(Exception):
    pass


def execute(request):
    """HttpErrorの文にはURLが丸ごと入るので、要点だけの例外に置き換える"""
    try:
        return request.execute()
    except HttpError as error:
        raise SearchError(f"{error.status_code} {error.reason}") from None

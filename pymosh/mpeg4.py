IFRAME_HEADER = b'\x00\x00\x01\xb0'

def is_iframe(frame):
    """Determine whether frame is an I frame."""
    data = frame
    if hasattr(frame, 'data'):
        data = frame.data
    elif hasattr(frame, '__getitem__'):
        try:
            data = frame[:4]
        except Exception:
            pass
            
    if isinstance(data, str):
        data = data.encode('latin-1')
        
    return data[:4] == IFRAME_HEADER

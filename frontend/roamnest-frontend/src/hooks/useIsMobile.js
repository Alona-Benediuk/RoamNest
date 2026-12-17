import { useSyncExternalStore } from 'react';

// true, якщо екран вужчий за 768px (телефон)
const QUERY = '(max-width: 768px)';
const subscribe = (cb) => {
    const mq = window.matchMedia(QUERY);
    mq.addEventListener('change', cb);
    return () => mq.removeEventListener('change', cb);
};
const useIsMobile = () => useSyncExternalStore(subscribe, () => window.matchMedia(QUERY).matches, () => false);

export default useIsMobile;
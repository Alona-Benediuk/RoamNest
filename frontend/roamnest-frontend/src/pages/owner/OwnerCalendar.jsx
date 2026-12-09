import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../../hooks/useAuth';
import { getOwnerBookings, getOwnerProperties } from '../../api/owner';
import OwnerMonthCalendar from '../../components/cabinet/OwnerMonthCalendar';
import { asList } from '../../components/cabinet/useCabinetData';
import './OwnerCalendar.css';

// Бекенду для закритих дат ще немає — поки зберігаємо їх у цьому браузері
const storageKey = (userId) => `rn-closed-dates-${userId}`;
const readClosed = (userId) => {
    try { return new Set(JSON.parse(localStorage.getItem(storageKey(userId)) || '[]')); } catch { return new Set(); }
};

const OwnerCalendar = () => {
    const navigate = useNavigate();
    const { user } = useAuth();
    const [properties, setProperties] = useState([]);
    const [bookings, setBookings] = useState([]);
    const [checked, setChecked] = useState([]);
    const [manage, setManage] = useState(false);
    const [closeMode, setCloseMode] = useState(false);
    const [closed, setClosed] = useState(() => (user ? readClosed(user.id) : new Set()));
    const [message, setMessage] = useState('');

    useEffect(() => {
        if (!user) return;
        getOwnerProperties(user.id).then((d) => {
            const list = asList(d);
            setProperties(list);
            setChecked(list.map((p) => p.id));
        }).catch(() => {});
        getOwnerBookings(user.id).then((d) => setBookings(asList(d))).catch(() => {});
    }, [user]);

    const toggleDay = (key) => {
        if (!closeMode) return;
        setClosed((prev) => {
            const next = new Set(prev);
            if (next.has(key)) next.delete(key); else next.add(key);
            return next;
        });
        setMessage('');
    };

    const save = () => {
        try {
            localStorage.setItem(storageKey(user.id), JSON.stringify([...closed]));
            setMessage('Збережено (поки лише в цьому браузері)');
        } catch {
            setMessage('Не вдалося зберегти');
        }
        setManage(false);
        setCloseMode(false);
    };

    const headAction = manage ? (
        <span className="rn-ocal__manage">Керування датами</span>
    ) : (
        <button type="button" className="rn-cal__pill rn-ocal__set" onClick={() => setManage(true)}>Встановити дати</button>
    );

    return (
        <div className="rn-ocal">
            <div className="rn-ocal__top">
                <button type="button" className="rn-ocal__back" onClick={() => navigate(-1)}>
                    <span aria-hidden="true">↰</span> Назад
                </button>
                <nav className="rn-ocal__crumbs">
                    <Link to="/">Головна</Link>\<Link to="/owner/dashboard">Кабінет</Link>\<span>Календар</span>
                </nav>
            </div>

            <div className={`rn-ocal__box ${manage ? 'is-manage' : ''}`}>
                {manage && (
                    <button type="button" className="rn-ocal__save" onClick={save}>Зберегти</button>
                )}

                <OwnerMonthCalendar
                    properties={properties}
                    bookings={bookings}
                    checked={manage ? checked : undefined}
                    onCheck={manage ? setChecked : undefined}
                    closed={closed}
                    onDayClick={manage && closeMode ? toggleDay : undefined}
                    headAction={headAction}
                />

                {manage && (
                    <div className="rn-ocal__bottom">
                        <label className={`rn-ocal__switch ${closeMode ? 'is-on' : ''}`}>
                            <input type="checkbox" checked={closeMode} onChange={(e) => setCloseMode(e.target.checked)} />
                            <span className="rn-ocal__knob" />
                            Закриті дати
                        </label>
                        <span className="rn-ocal__hint">
                            {closeMode ? 'Натискайте на дні, щоб закрити або відкрити їх для бронювання' : 'Увімкніть, щоб позначати закриті дати'}
                        </span>
                    </div>
                )}
                {message && <p className="rn-ocal__msg">{message}</p>}
            </div>
        </div>
    );
};

export default OwnerCalendar;
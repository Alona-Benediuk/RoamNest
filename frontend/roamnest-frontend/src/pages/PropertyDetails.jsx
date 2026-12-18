import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { MapContainer, TileLayer, CircleMarker } from 'react-leaflet';
import { getPropertyById } from '../api/properties';
import { getPropertyReviews } from '../api/reviews';
import { useAuth } from '../hooks/useAuth';
import { useFavorites } from '../hooks/useFavorites';
import useIsMobile from '../hooks/useIsMobile';
import Icon from '../components/common/Icon';
import { asList } from '../components/cabinet/useCabinetData';
import placeholder from '../assets/property-placeholder.jpg';
import './owner/OwnerPropertyView.css'; // спільний вигляд картки житла (той самий макет)
import './PropertyDetails.css';

/* ---------- допоміжне ---------- */
const DAY = 24 * 60 * 60 * 1000;
const AMENITY_ICON = [
    [/пляж|beach/i, 'beach'], [/балкон|терас|balcony/i, 'balcony'], [/pet|тварин/i, 'paw'],
    [/прал|washing/i, 'washer'], [/мікрохв|microwave/i, 'microwave'], [/ванн|bath/i, 'tub'],
    [/барбек|bbq|гриль/i, 'grill'], [/паркін|парков|parking/i, 'car'], [/wi-?fi|інтернет/i, 'wifi'],
    [/кондиц|air/i, 'snowflake'], [/басейн|pool/i, 'pool'], [/кухн|kitchen/i, 'kitchen'],
    [/телев|tv/i, 'tv'], [/фен|hair/i, 'hairdryer'], [/холод|fridge/i, 'fridge'],
];
const amenityIcon = (name) => AMENITY_ICON.find(([re]) => re.test(name))?.[1] || 'home';
const plural = (n, one, few, many) => {
    const m10 = n % 10, m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return one;
    if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
    return many;
};
const persons = (n) => `${n} ${plural(n, 'особа', 'особи', 'осіб')}`;
const hhmm = (t, d) => (t ? String(t).slice(0, 5) : d);
const avg = (list, key) => (list.length ? list.reduce((s, r) => s + (Number(r[key]) || 0), 0) / list.length : 0);
const fmt = (n) => String(Math.round(n * 10) / 10);
const scoreWord = (n) => (n >= 9 ? 'Відмінно' : n >= 8 ? 'Дуже добре' : n >= 6 ? 'Добре' : 'Задовільно');
const MONTHS = ['січень', 'лютий', 'березень', 'квітень', 'травень', 'червень', 'липень', 'серпень', 'вересень', 'жовтень', 'листопад', 'грудень'];
const today = () => {
    const d = new Date();
    const tzOffset = d.getTimezoneOffset() * 60000;
    return new Date(d.getTime() - tzOffset).toISOString().split('T')[0];
};
const shortDate = (s) => new Date(`${s}T00:00:00`).toLocaleDateString('uk-UA', { day: 'numeric', month: 'short' });
const MULTI = ['HOTEL', 'HOSTEL'];


const UA = {
    'air conditioning': 'Кондиціонер', kitchen: 'Кухня', parking: 'Паркінг', 'free parking': 'Паркінг',
    'pet friendly': 'Можна з тваринами', 'swimming pool': 'Басейн', pool: 'Басейн', tv: 'Телевізор',
    'washing machine': 'Пральна машина', balcony: 'Балкон', beach: 'Пляж', bbq: 'Барбекю', wifi: 'Wi-Fi', 'wi-fi': 'Wi-Fi',
};
const uaAmenities = (list = []) => {
    const seen = new Map();
    list.forEach((a) => {
        const raw = (a?.name || '').trim();
        const name = /[а-яіїєґ]/i.test(raw) ? raw : UA[raw.toLowerCase()] || raw;
        const key = name.toLowerCase();
        if (name && !seen.has(key)) seen.set(key, { id: a.id ?? key, name });
    });
    return [...seen.values()];
};

/* ---------- блок бронювання (праворуч на компʼютері, у нижній шторці на телефоні) ---------- */
const BookingFields = ({ checkIn, checkOut, guests, maxGuests, setCheckIn, setCheckOut, setGuests }) => (
    <div className="rn-pd-fields">
        <label className="rn-pd-field">
            <Icon name="checkIn" size="22" />
            <span><b>Вʼїзд</b><input type="date" min={today()} value={checkIn} onChange={(e) => setCheckIn(e.target.value)} /></span>
        </label>
        <label className="rn-pd-field">
            <Icon name="checkOut" size="22" />
            <span><b>Виїзд</b><input type="date" min={checkIn || today()} value={checkOut} onChange={(e) => setCheckOut(e.target.value)} /></span>
        </label>
        <label className="rn-pd-field">
            <Icon name="people" size="22" />
            <span><b>Кількість</b>
                {maxGuests == null ? (
                    <input type="number" min="1" step="1" value={guests} onChange={(e) => setGuests(e.target.value === '' ? '' : Number(e.target.value))} />
                ) : (
                    <select value={guests} onChange={(e) => setGuests(Number(e.target.value))}>
                        {Array.from({ length: maxGuests }, (_, i) => i + 1).map((n) => <option key={n} value={n}>{persons(n)}</option>)}
                    </select>
                )}
            </span>
        </label>
    </div>
);

const CancelLine = ({ checkIn }) => {
    const freeUntil = checkIn ? shortDate(new Date(new Date(`${checkIn}T00:00:00`) - DAY).toISOString().slice(0, 10)) : 'до заїзду';
    return (
        <div className="rn-pd-cancel">
            <h3>Скасування бронювання</h3>
            <div className="rn-pd-cancel__line">
                <span style={{ left: '30%' }}><i>{freeUntil}</i><small>Повне повернення</small></span>
                <span style={{ left: '84%' }}><i>Заїзд</i><small>Повернення відсутнє</small></span>
            </div>
        </div>
    );
};

/* ================================================================== */

const PropertyDetails = () => {
    const { id } = useParams();
    const { user } = useAuth();
    const navigate = useNavigate();
    const { isFavorite, toggleFavorite } = useFavorites();
    const isMobile = useIsMobile();

    const [property, setProperty] = useState(null);
    const [reviews, setReviews] = useState([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');
    const [photo, setPhoto] = useState(0);
    const [unitId, setUnitId] = useState(null);
    const [checkIn, setCheckIn] = useState('');
    const [checkOut, setCheckOut] = useState('');
    const [guests, setGuests] = useState(2);
    const [formError, setFormError] = useState('');
    const [sheetOpen, setSheetOpen] = useState(false); // шторка бронювання на телефоні

    useEffect(() => {
        let alive = true;
        Promise.all([getPropertyById(id), getPropertyReviews(id).catch(() => [])])
            .then(([p, r]) => {
                if (!alive) return;
                setProperty(p);
                setReviews(asList(r));
                setUnitId(p.rental_units?.[0]?.id ?? null);
            })
            .catch(() => alive && setError('Не вдалося завантажити інформацію про житло.'))
            .finally(() => alive && setLoading(false));
        return () => { alive = false; };
    }, [id]);

    if (loading) return <div className="loader">Завантаження...</div>;
    if (error || !property) return <div className="error-text">{error || 'Обʼєкт не знайдено'}</div>;

    const units = property.rental_units || [];
    const unit = units.find((u) => u.id === unitId) || units[0];
    const multi = MULTI.includes(property.property_type) || units.length > 1;
    const maxGuests = property.property_type === 'HOSTEL' ? null : unit?.max_guests || null;
    const guestCount = maxGuests ? Math.min(guests, maxGuests) : guests;
    const price = Number(unit?.price_per_night) || 0;
    const nights = checkIn && checkOut ? Math.max(0, Math.round((new Date(checkOut) - new Date(checkIn)) / DAY)) : 0;
    const images = property.images || [];
    const gallery = images.length ? images.map((i) => i.image_url) : [placeholder];
    const lat = Number(property.latitude);
    const lng = Number(property.longitude);
    const hasCoords = Number.isFinite(lat) && Number.isFinite(lng) && property.latitude != null;
    const amenities = uaAmenities(property.amenities);
    const hasParking = amenities.some((a) => /паркін|парков|parking/i.test(a.name));
    const policy = property.policy || {};

    const instructions = [...(policy.checkout_instructions || [])].sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0));
    const isFav = isFavorite(id);
    const avgOverall = avg(reviews, 'overall_rating');
    const stripPhotos = (reviews.flatMap((r) => (r.images || []).map((i) => i.image_url)).filter(Boolean).length
        ? reviews.flatMap((r) => (r.images || []).map((i) => i.image_url)).filter(Boolean)
        : gallery).slice(0, 8);

    const onFavorite = async () => {
        if (!user) { navigate('/register'); return; }
        await toggleFavorite(id, property);
    };


    const goCheckout = () => {
        if (!user) { navigate('/register'); return; }
        setSheetOpen(true);
        if (user.role && String(user.role).toUpperCase() !== 'USER') {
            setFormError('Бронювання доступне лише для гостей (роль USER).');
            return;
        }
        if (!Number.isInteger(guestCount) || guestCount < 1) {
            setFormError('Вкажіть цілу кількість гостей від 1.');
            return;
        }
        if (!unit) { setFormError('Немає доступних номерів.'); return; }
        if (!checkIn || !checkOut) { setFormError('Оберіть дати заїзду та виїзду.'); return; }
        if (checkIn < today()) { setFormError('Дата заїзду не може бути в минулому.'); return; }
        if (nights < 1) { setFormError('Дата виїзду має бути пізніше за дату заїзду.'); return; }
        navigate('/checkout', {
            state: {
                propertyId: property.id,
                property_id: property.id,
                property,
                rental_unit_id: unit.id,
                rentalUnitId: unit.id,
                roomId: unit.id,
                check_in: checkIn,
                check_out: checkOut,
                checkIn,
                checkOut,
                guests: guestCount,
            },
        });
    };
    const chooseUnit = (u) => {
        setUnitId(u.id);
        setFormError('');
        if (isMobile) setSheetOpen(true);
        else window.scrollTo({ top: 0, behavior: 'smooth' });
    };

    const fieldsProps = { checkIn, checkOut, guests: guestCount, maxGuests, setCheckIn, setCheckOut, setGuests };
    const priceBox = (
        <div className="rn-pd-price">
            <span className="rn-pd-price__big">${nights ? Math.round(price * nights).toLocaleString('uk-UA') : Math.round(price)}</span>
            <span>${Math.round(price)} за ніч{nights ? ` × ${nights} ${plural(nights, 'ніч', 'ночі', 'ночей')}` : ''}</span>
            <span className="rn-pd-price__note">Усі податки та збори включено</span>
        </div>
    );

    return (
        <div className="rn-pv rn-pd">
            {/* ---------- Фото ---------- */}
            <section className="rn-pv-hero" style={{ backgroundImage: `url(${gallery[photo % gallery.length]})` }}>
                <div className="rn-pv-hero__top">
                    <button type="button" className="rn-pv-back" onClick={() => navigate(-1)}>
                        <span aria-hidden="true">↰</span> Назад
                    </button>
                    <nav className="rn-pv-crumbs">
                        <Link to="/">Головна</Link>\<Link to="/search">Варіанти проживання</Link>\<span>{property.title}</span>
                        {user && <>\<Link to={user.role === 'OWNER' ? '/owner/dashboard' : '/profile'}>Кабінет</Link></>}
                    </nav>
                </div>
                {gallery.length > 1 && (
                    <>
                        <button type="button" className="rn-pv-hero__arrow is-left" onClick={() => setPhoto((p) => (p - 1 + gallery.length) % gallery.length)} aria-label="Попереднє фото">‹</button>
                        <button type="button" className="rn-pv-hero__arrow is-right" onClick={() => setPhoto((p) => (p + 1) % gallery.length)} aria-label="Наступне фото">›</button>
                    </>
                )}
                <div className="rn-pv-hero__dots">
                    {gallery.map((src, i) => (
                        <button key={src} type="button" className={i === photo % gallery.length ? 'is-active' : ''} onClick={() => setPhoto(i)} aria-label={`Фото ${i + 1}`} />
                    ))}
                </div>
            </section>

            <div className="rn-pv__layout">
                {/* ================= Ліва колонка ================= */}
                <div className="rn-pv__main">
                    <div className="rn-pv-block rn-pd-head">
                        <h1 className="rn-pv-title">{property.title}</h1>
                        {isMobile && (
                            <button type="button" className={`rn-pd-heart ${isFav ? 'is-on' : ''}`} onClick={onFavorite} aria-pressed={isFav} aria-label={isFav ? 'Прибрати з обраного' : 'Додати в обране'}>
                                {isFav ? '♥' : '♡'}
                            </button>
                        )}
                    </div>

                    <div className="rn-pv-row">
                        {!multi && unit && (
                            <div className="rn-pv-block">
                                <h2 className="rn-pv-h2">Дім</h2>
                                <div className="rn-pv-home">
                                    <div className="rn-pv-home__item"><Icon name="bath" size="22" /><span>Ванна кімната<br />({unit.bathrooms ?? 1})</span></div>
                                    <div className="rn-pv-home__item"><Icon name="bed" size="22" /><span>Спальня<br />({unit.bedrooms ?? 1})</span></div>
                                    <div className="rn-pv-home__item"><Icon name="peopleFill" size="22" /><span>{persons(maxGuests)}</span></div>
                                </div>
                            </div>
                        )}
                        <div className="rn-pv-block rn-pv-block--grow">
                            <h2 className="rn-pv-h2">Адреса</h2>
                            <div className="rn-pv-address">
                                <div className="rn-pv-address__map">
                                    {hasCoords && (
                                        <MapContainer center={[lat, lng]} zoom={12} zoomControl={false} dragging={false} scrollWheelZoom={false} doubleClickZoom={false} attributionControl={false} style={{ width: '100%', height: '100%' }}>
                                            <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
                                            <CircleMarker center={[lat, lng]} radius={5} pathOptions={{ color: '#102A6B', fillOpacity: 1 }} />
                                        </MapContainer>
                                    )}
                                </div>
                                <div className="rn-pv-address__text">
                                    {hasCoords && <a href={`https://www.openstreetmap.org/?mlat=${lat}&mlon=${lng}#map=15/${lat}/${lng}`} target="_blank" rel="noreferrer">Відкрити мапу</a>}
                                    <p>{[property.address, property.city, property.country].filter(Boolean).join(', ')}</p>
                                    {hasParking && <span className="rn-pv-parking"><Icon name="car" size="14" /> Парковка на території</span>}
                                </div>
                            </div>
                        </div>
                    </div>

                    {amenities.length > 0 && (
                        <div className="rn-pv-block">
                            <h2 className="rn-pv-h2">Зручності</h2>
                            <div className="rn-pv-panel rn-pv-amenities">
                                {amenities.map((a) => <span key={a.id} className="rn-pv-pill"><Icon name={amenityIcon(a.name)} size="20" /> {a.name}</span>)}
                            </div>
                        </div>
                    )}

                    <div className="rn-pv-block">
                        <h2 className="rn-pv-h2">Правила проживання</h2>
                        <div className="rn-pv-rules">
                            <div className="rn-pv-rules__col">
                                <div className="rn-pv-rule"><b>Заїзд:</b> після {hhmm(policy.check_in_time, '14:00')}<br /><b>Виїзд:</b> до {hhmm(policy.check_out_time, '11:00')}</div>
                                <div className="rn-pv-rule"><b>Мінімальний вік для оренди:</b> {policy.minimum_age ?? 18} років</div>
                                <div className="rn-pv-rule"><b>Максимальна кількість гостей:</b> {persons(maxGuests)}</div>
                                <div className="rn-pv-rule"><b>Проживання з тваринами:</b> {policy.pets_allowed ? 'дозволено' : 'заборонено'}</div>
                            </div>
                            <div className="rn-pv-rules__col">
                                <div className="rn-pv-rule rn-pv-rule--round">
                                    <b>Проживання з дітьми:</b>{' '}
                                    {policy.children_allowed === false ? 'заборонено' : `дозволено для дітей віком від ${policy.children_min_age ?? 0} до ${policy.children_max_age ?? 17} років`}
                                </div>
                                <div className="rn-pv-rule rn-pv-rule--round rn-pv-rule--tall">
                                    {instructions.length
                                        ? (
                                            <>
                                                <b>Інструкції щодо виїзду:</b>
                                                <ul className="rn-pd-instr">
                                                    {instructions.map((x) => <li key={x.id ?? x.title}>{x.title}{x.description ? ` - ${x.description}` : ''}</li>)}
                                                </ul>
                                            </>
                                        )
                                        : policy.smoking_allowed
                                            ? <><b>Куріння дозволено.</b> Просимо прибирати за собою недопалки та сміття.</>
                                            : <><b>Куріння заборонено.</b> Куріння всередині приміщення тягне за собою штраф.</>}
                                </div>
                            </div>
                        </div>
                    </div>

                    {property.additional_information && (
                        <div className="rn-pv-block">
                            <h2 className="rn-pv-h2">Додаткова інформація</h2>
                            <div className="rn-pv-extra">{property.additional_information}</div>
                        </div>
                    )}

                    {property.description && (
                        <div className="rn-pv-block">
                            <h2 className="rn-pv-h2">Опис</h2>
                            <div className="rn-pv-panel rn-pv-desc"><h3>Про це житло</h3><p>{property.description}</p></div>
                        </div>
                    )}

                    <div className="rn-pv-block">
                        <h2 className="rn-pv-h2">Відгуки</h2>
                        {reviews.length ? (
                            <>
                                <div className="rn-pv-reviews-top">
                                    <div className="rn-pv-score">
                                        <span className="rn-pv-score__big"><b>{fmt(avgOverall)}</b>/10</span>
                                        <span className="rn-pv-score__count">({reviews.length}) {plural(reviews.length, 'перевірений відгук', 'перевірені відгуки', 'перевірених відгуків')}</span>
                                        <div className="rn-pv-score__tiles">
                                            {[['cleanliness', 'Чистота'], ['location', 'Локація'], ['amenities', 'Зручності']].map(([k, l]) => (
                                                <span key={k}><b>{fmt(avg(reviews, k))}</b>{l}</span>
                                            ))}
                                        </div>
                                    </div>
                                    <div className="rn-pv-strip">{stripPhotos.map((src) => <img key={src} src={src} alt="" />)}</div>
                                </div>
                                <div className="rn-pv-review-track">
                                    {reviews.map((r) => (
                                        <article className="rn-pv-review" key={r.id}>
                                            <span className="rn-pv-review__score">{r.overall_rating}/10</span>
                                            <span className="rn-pv-review__word">{scoreWord(r.overall_rating)}</span>
                                            <p className="rn-pv-review__text">{r.comment || 'Без коментаря'}</p>
                                            <div className="rn-pv-review__who">
                                                <b>{[r.author_first_name, r.author_last_name].filter(Boolean).join(' ') || 'Гість'}</b>
                                                {r.stay_nights ? <span>Тривалість проживання: {r.stay_nights} {plural(r.stay_nights, 'ніч', 'ночі', 'ночей')} • {MONTHS[(r.stay_month || 1) - 1]} {r.stay_year} р.</span> : null}
                                            </div>
                                        </article>
                                    ))}
                                </div>
                            </>
                        ) : <p className="rn-pv-empty">Відгуків поки немає.</p>}
                    </div>

                    {/* Вибір номера - для готелів і хостелів */}
                    {multi && units.length > 0 && (
                        <div className="rn-pv-block rn-pd-rooms">
                            <h2 className="rn-pd-rooms__head">Виберіть номер</h2>
                            {units.map((u) => (
                                <article className={`rn-pd-room ${u.id === unit?.id ? 'is-chosen' : ''}`} key={u.id}>
                                    <div className="rn-pd-room__info">
                                        <img src={u.images?.[0]?.image_url || gallery[0]} alt="" />
                                        <h3>{u.title || 'Номер'}</h3>
                                        <div className="rn-pd-room__specs">
                                            <span><Icon name="bed" size="18" /> {u.beds ?? u.bedrooms ?? 1} {plural(u.beds ?? 1, 'ліжко', 'ліжка', 'ліжок')}</span>
                                            <span><Icon name="peopleFill" size="18" /> до {u.max_guests ?? 1}</span>
                                            {u.area ? <span>{u.area} м²</span> : null}
                                        </div>
                                        {uaAmenities(u.amenities).length > 0 && (
                                            <div className="rn-pd-room__amen">
                                                {uaAmenities(u.amenities).map((a) => <span key={a.id}><Icon name={amenityIcon(a.name)} size="14" /> {a.name}</span>)}
                                            </div>
                                        )}
                                    </div>
                                    <div className="rn-pd-room__tariff">
                                        <ul><li>Безкоштовне скасування до дня заїзду</li><li>Оплата після підтвердження власником</li></ul>
                                        <div className="rn-pd-room__price">
                                            <b>${Math.round(Number(u.price_per_night) || 0)}</b><small>За ніч</small>
                                            <button type="button" onClick={() => chooseUnit(u)}>{u.id === unit?.id ? 'Обрано' : 'Обрати'}</button>
                                        </div>
                                    </div>
                                </article>
                            ))}
                        </div>
                    )}

                    <div className="rn-pv-block">
                        <h2 className="rn-pv-h2">Є запитання?</h2>
                        <div className="rn-pd-ask">
                            <span className="rn-pd-ask__avatar"><Icon name="user" size="60%" /></span>
                            <button type="button" disabled title="Чат з власником скоро зʼявиться">Написати власнику</button>
                        </div>
                    </div>
                </div>

                {/* ================= Права колонка (компʼютер) ================= */}
                {!isMobile && (
                    <aside className="rn-pv__side">
                        <div className="rn-pd-book">
                            <span className="rn-pd-book__ok"><Icon name="bird" size="14" /> Безкоштовне скасування до заїзду</span>
                            <button type="button" className={`rn-pd-book__heart ${isFav ? 'is-on' : ''}`} onClick={onFavorite} aria-label="Обране">{isFav ? '♥' : '♡'}</button>
                            {multi && unit && <p className="rn-pd-book__unit">{unit.title || 'Номер'}</p>}
                            <BookingFields {...fieldsProps} />
                            {priceBox}
                            {formError && <p className="rn-pd-error" role="alert">{formError}</p>}
                            <button type="button" className="rn-pd-book__next" onClick={goCheckout}>Далі</button>
                        </div>
                        <CancelLine checkIn={checkIn} />
                    </aside>
                )}
            </div>

            {/* ================= Шторка бронювання (телефон) ================= */}
            {isMobile && (
                <div className={`rn-pd-sheet ${sheetOpen ? 'is-open' : ''}`}>
                    <button type="button" className="rn-pd-sheet__toggle" onClick={() => setSheetOpen((v) => !v)} aria-expanded={sheetOpen} aria-label={sheetOpen ? 'Згорнути' : 'Розгорнути бронювання'}>
                        <Icon name="arrowDown" size="24" />
                    </button>
                    <div className="rn-pd-sheet__bar">
                        {priceBox}
                        <button type="button" className="rn-pd-sheet__book" onClick={goCheckout}>
                            Забронювати <Icon name="bird" size="22" />
                        </button>
                    </div>
                    {sheetOpen && (
                        <div className="rn-pd-sheet__body">
                            {multi && unit && <p className="rn-pd-book__unit">{unit.title || 'Номер'}</p>}
                            <BookingFields {...fieldsProps} />
                            {formError && <p className="rn-pd-error" role="alert">{formError}</p>}
                            <CancelLine checkIn={checkIn} />
                        </div>
                    )}
                </div>
            )}
        </div>
    );
};

export default PropertyDetails;

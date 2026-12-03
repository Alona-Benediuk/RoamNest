import { useState } from 'react';

const Triangle = () => (
    <svg width="22" height="18" viewBox="0 0 22 18" aria-hidden="true">
        <path d="M2 2h18L11 16Z" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinejoin="round" />
    </svg>
);

/* Блок кабінету з помаранчевою смугою ▽ знизу.
   Показує перші `visible` елементів, смуга розгортає решту */
const CabinetSection = ({ title, badge, items = [], visible = 2, renderItem, empty, children }) => {
    const [open, setOpen] = useState(false);
    const list = open ? items : items.slice(0, visible);
    const canToggle = items.length > visible;

    return (
        <section className="rn-cab-section">
            <div className="rn-cab-section__box">
                <h2 className="rn-cab-section__title">
                    {title}
                    {badge ? <span className="rn-cab-badge">{badge}</span> : null}
                </h2>
                {children}
                {renderItem && (list.length ? list.map(renderItem) : <p className="rn-cab-empty">{empty}</p>)}
            </div>

            <button
                type="button"
                className={`rn-cab-section__toggle ${open ? 'is-open' : ''}`}
                onClick={() => setOpen((v) => !v)}
                disabled={!canToggle}
                aria-expanded={open}
                aria-label={open ? 'Згорнути' : 'Показати все'}
            >
                <Triangle />
            </button>
        </section>
    );
};

export default CabinetSection;
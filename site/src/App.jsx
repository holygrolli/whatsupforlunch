import React, { useState, useEffect } from 'react';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import { faCircleInfo, faLink } from '@fortawesome/free-solid-svg-icons';
import { filterLocationsForDate, formatDateLocal } from './menuUtils';

function LocationDetails({ details }) {
  if (details.length === 0) {
    return null;
  }
  return (
    <label>
      | <FontAwesomeIcon icon={faCircleInfo} style={{ color: '#000000' }} /> {details.join(', ')}
    </label>
  );
}

function VersionInfo() {
  const ver = import.meta.env.REACT_APP_VERSION || 'SNAPSHOT';
  const hash = import.meta.env.REACT_APP_HASH || 'main';
  return (
    <div className="text-center small">
      Release <a href={`https://github.com/holygrolli/whatsupforlunch/releases/tag/${ver}`}>{ver}</a> | Source:{' '}
      <a href={`https://github.com/holygrolli/whatsupforlunch/commit/${hash}`}>{hash}</a>{' '}
    </div>
  );
}

function App() {
  const [data, setData] = useState([]);
  const [filteredData, setFilteredData] = useState([]);
  const [selectedDate, setSelectedDate] = useState('');

  useEffect(() => {
    let cancelled = false;
    fetch(`${import.meta.env.BASE_URL}data.json`)
      .then((response) => {
        if (!response.ok) {
          throw new Error(`Failed to fetch data.json: ${response.status}`);
        }
        return response.json();
      })
      .then((json) => {
        if (!cancelled) {
          setData(json.locations || []);
        }
      })
      .catch((error) => {
        console.error(error);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const handleDateChange = (event) => {
    setSelectedDate(event.target.value);
  };

  useEffect(() => {
    setSelectedDate(formatDateLocal());
  }, []);

  useEffect(() => {
    setFilteredData(filterLocationsForDate(data, selectedDate));
  }, [selectedDate, data]);

  return (
    <div className="container">
      <h1>What's up for lunch?</h1>
      <label>
        Datum auswählen:&nbsp;
        <input type="date" value={selectedDate} onChange={handleDateChange} />
      </label>
      {filteredData.map((location) => (
        <div key={location.name} className="mt-3 p-2 border border-dark rounded">
          <h2>{location.name}</h2>
          <div>
            <a href={location.link}>
              <FontAwesomeIcon icon={faLink} style={{ color: '#000000' }} />
            </a>{' '}
            <LocationDetails details={location.details} />
          </div>
          {(location.meals.day.length > 0 || location.meals.week.length > 0) && (
            <table className="table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th style={{ width: '100px' }}>Preis</th>
                </tr>
              </thead>
              <tbody>
                {location.meals.day.length > 0 && location.meals.week.length > 0 && (
                  <tr>
                    <td colSpan="2" className="text-left fw-bold">
                      Tagesangebot
                    </td>
                  </tr>
                )}
                {location.meals.day.map((meal) => (
                  <tr key={meal.desc}>
                    <td>{meal.desc}</td>
                    <td>{meal.price}</td>
                  </tr>
                ))}
                {location.meals.day.length > 0 && location.meals.week.length > 0 && (
                  <tr>
                    <td colSpan="2" className="text-left fw-bold">
                      Wochenangebot
                    </td>
                  </tr>
                )}
                {location.meals.week.map((meal) => (
                  <tr key={meal.desc}>
                    <td>{meal.desc}</td>
                    <td>{meal.price}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      ))}
      <div className="pt-1">
        <VersionInfo />
      </div>
    </div>
  );
}

export default App;

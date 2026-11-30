// Package models stores the models for the postgreSQL databases.
package models

import (
	"encoding/json"
	"fmt"
	"math"
	"slices"
	"strconv"
	"time"

	"github.com/lib/pq"
	"gorm.io/gorm"
)

/* ----- Models ----- */

// Component is the model for the components table.
type Component struct {
	ID             int64           `json:"id" gorm:"column:id;autoincrement;primaryKey"`
	Index          string          `json:"index" gorm:"column:index;type:varchar;unique;not null"     `
	Name           string          `json:"name" gorm:"column:name;type:varchar;not null"`
}

// QueryCharts is the model for the query_charts table.
type QueryCharts struct {
	Index string                   `json:"index"      gorm:"column:index;type:varchar"`
	HistoryConfig  json.RawMessage `json:"history_config" gorm:"column:history_config;type:json"`
	MapConfigIDs   pq.Int64Array   `json:"-" gorm:"column:map_config_ids;type:integer[]"`
	MapFilter      json.RawMessage `json:"map_filter" gorm:"column:map_filter;type:json"`
	TimeFrom       string          `json:"time_from" gorm:"column:time_from;type:varchar"`
	TimeTo         *string         `json:"time_to" gorm:"column:time_to;type:varchar"`
	UpdateFreq     *int64          `json:"update_freq" gorm:"column:update_freq;type:integer"`
	UpdateFreqUnit string          `json:"update_freq_unit" gorm:"column:update_freq_unit;type:varchar"`
	Source         string          `json:"source" gorm:"column:source;type:varchar"`
	ShortDesc      string          `json:"short_desc" gorm:"column:short_desc;type:text"`
	LongDesc       string          `json:"long_desc" gorm:"column:long_desc;type:text"`
	UseCase        string          `json:"use_case" gorm:"column:use_case;type:text"`
	Links          pq.StringArray  `json:"links" gorm:"column:links;type:text[]"`
	Contributors   pq.StringArray  `json:"contributors" gorm:"column:contributors;type:text[]"`
	CreatedAt      time.Time       `json:"-" gorm:"column:created_at;type:timestamp with time zone;not null"`
	UpdatedAt      time.Time       `json:"updated_at" gorm:"column:updated_at;type:timestamp with time zone;not null"`
	QueryType      string          `json:"query_type" gorm:"column:query_type;type:varchar"`
	QueryChart     string          `json:"-" gorm:"column:query_chart;type:text"`
	QueryHistory   string          `json:"-" gorm:"column:query_history;type:text"`
	City		   string          `json:"city" gorm:"column:city;type:text"`
	EnableAiSummary bool           `json:"enable_ai_summary" gorm:"column:enable_ai_summary;type:bool"`
}

type CityComponent struct{
	ID             int64           `json:"id"`
	Index          string          `json:"index"`
	Name           string          `json:"name"`
	ChartConfig    json.RawMessage `json:"chart_config"`
	HistoryConfig  json.RawMessage `json:"history_config"`
	MapConfigIDs   pq.Int64Array   `json:"-"  gorm:"type:integer[]"`
	MapConfig      json.RawMessage `json:"map_config"`
	MapFilter      json.RawMessage `json:"map_filter"`
	TimeFrom       string          `json:"time_from"`
	TimeTo         *string         `json:"time_to"`
	UpdateFreq     *int64          `json:"update_freq"`
	UpdateFreqUnit string          `json:"update_freq_unit"`
	Source         string          `json:"source"`
	ShortDesc      string          `json:"short_desc"`
	LongDesc       string          `json:"long_desc"`
	UseCase        string          `json:"use_case"`
	Links          pq.StringArray  `json:"links" gorm:"type:text[]"`
	Contributors   pq.StringArray  `json:"contributors" gorm:"type:text[]"`
	CreatedAt      time.Time       `json:"-"`
	UpdatedAt      time.Time       `json:"updated_at"`
	QueryType      string          `json:"query_type"`
	QueryChart     string          `json:"-"`
	QueryHistory   string          `json:"-"`
	City		   string          `json:"city"`
	EnableAiSummary bool           `json:"enable_ai_summary" gorm:"column:enable_ai_summary;type:bool"`
}

type CityComponentScore struct{
	ID             int64           `json:"id"`
	Index          string          `json:"index"`
	Name           string          `json:"name"`
	City		   string          `json:"city"`
	Score 		   float64         `json:"score"`
}

// ComponentMap is the model for the component_maps table.
type ComponentMap struct {
	ID       int64            `json:"id" gorm:"column:id;autoincrement;primaryKey"`
	Index    string           `json:"index"      gorm:"column:index;type:varchar;not null"`
	Title    string           `json:"title"      gorm:"column:title;type:varchar;not null"`
	Type     string           `json:"type"       gorm:"column:type;type:varchar;not null"`
	Source   string           `json:"source"     gorm:"column:source;type:varchar;not null"`
	Size     *string          `json:"size"       gorm:"column:size;type:varchar"`
	Icon     *string          `json:"icon"       gorm:"column:icon;type:varchar"`
	Paint    *json.RawMessage `json:"paint" gorm:"column:paint;type:json"`
	Property *json.RawMessage `json:"property" gorm:"column:property;type:json"`
}

// ComponentChart is the model for the component_charts table.
type ComponentChart struct {
	Index string         `json:"index"      gorm:"column:index;type:varchar;primaryKey"     `
	Color pq.StringArray `json:"color" gorm:"column:color;type:varchar[]"`
	Types pq.StringArray `json:"types" gorm:"column:types;type:varchar[]"`
	Unit  string         `json:"unit" gorm:"column:unit;type:varchar"`
}

// QuertChartAndConponentForQdrant defines the structure for query_charts&component data fetched for Qdrant.
// It's a subset of fields from query_charts and components.
type QuertChartAndConponentForQdrant struct {
    ID       int64  `gorm:"column:id"`
    Index    string `gorm:"column:index"`
    Name     string `gorm:"column:name"`
    City     string `gorm:"column:city"`
    LongDesc string `gorm:"column:long_desc"`
    UseCase  string `gorm:"column:use_case"`
}

/* ----- Handlers ----- */

// publicDashboardComponentSubquery returns component ids that appear on the taipei or metrotaipei dashboards.
// This is the same set the component search shows to non-admin users.
func publicDashboardComponentSubquery() *gorm.DB {
	subQueryGroups := DBManager.Table("groups").Select("id").Where("is_personal IS FALSE AND name IN ?", []string{"taipei", "metrotaipei"})
	subQueryDashboards := DBManager.Table("dashboard_groups").Select("dashboard_id").Where("group_id IN (?)", subQueryGroups)
	return DBManager.Table("dashboards").Select("DISTINCT unnest(components)").Where("id IN (?)", subQueryDashboards)
}

// GetPublicComponentsForQdrant fetches query_chart rows placed on a theme dashboard of that same city.
// A taipei row counts only when the component is on a taipei theme; a metrotaipei row counts only on a metrotaipei theme.
// Existing as a city component without being added to a theme is not enough. This data rebuilds the Qdrant vector index.
func GetPublicComponentsForQdrant() (results []QuertChartAndConponentForQdrant, err error) {
    err = DBManager.Table("query_charts as qc").
        Select("c.id, qc.index, c.name, qc.city, qc.long_desc, qc.use_case").
        Joins("INNER JOIN components c ON qc.index = c.index").
        Where(`c.id IN (
			SELECT DISTINCT component_id
			FROM dashboards d
			INNER JOIN dashboard_groups dg ON dg.dashboard_id = d.id
			INNER JOIN groups g ON g.id = dg.group_id
			CROSS JOIN LATERAL unnest(d.components) AS component_id
			WHERE g.is_personal IS FALSE
			  AND g.name IN ('taipei', 'metrotaipei')
			  AND g.name = qc.city
		)`).
        Scan(&results).Error

    if err != nil {
        return nil, err
    }

    return results, nil
}

// createTempComponentDB joins the components, component_maps, and component_charts tables and selects the columns to return.
func createTempComponentDB() *gorm.DB {
	subQuery1 := DBManager.Table("components").
	Select("components.id,components.index,components.name,row_to_json(component_charts.*) AS chart_config").
	Joins("JOIN component_charts ON components.index = component_charts.index")

	subQuery2 := DBManager.Table("query_charts").
	Select("query_charts.index,query_charts.city,json_agg(row_to_json(component_maps.*)) as map_config").
	Joins("LEFT JOIN unnest(query_charts.map_config_ids) AS id_value on true").
	Joins("LEFT JOIN component_maps ON id_value = component_maps.id").
	Group("query_charts.index, query_charts.city")

	query := DBManager.Table("(?) as components", subQuery1).
		Select("*").
		Joins("LEFT JOIN (?) as qc ON components.index = qc.index", subQuery2).
		Joins("LEFT JOIN query_charts ON components.index = query_charts.index AND qc.city = query_charts.city")

	return query
}

func GetAllComponents(city string, pageSize int, pageNum int, sort string, order string, filterBy string, filterMode string, filterValue string, searchByIndex string, searchByName string, publicOnly bool) (components []CityComponent, totalComponents int64, resultNum int64, err error) {
	componentsColumn := []string{"id","index","name"}
	queryChartsColumn := []string{"update_freq","source","short_desc","long_desc","use_case","links","contributors","query_type"}
	allColumns := append(componentsColumn, queryChartsColumn...)
	sortTable := "query_charts"
	if slices.Contains(componentsColumn, sort) {
		sortTable = "components"
	}
	// Preserve the existing behavior of ignoring unsupported component columns.
	if !slices.Contains(allColumns, sort) {
		sort = ""
	}
	sortOrder, err := buildSortOrder(sort, order, sortTable, allColumns)
	if err != nil {
		return components, 0, 0, err
	}

	tempDB := createTempComponentDB()

	// Non-admins only see components placed on the taipei and metrotaipei dashboards.
	if publicOnly {
		tempDB = tempDB.Where("components.id IN (?)", publicDashboardComponentSubquery())
	}

	// Count the total amount of components
	tempDB.Count(&totalComponents)

	if city != ""{
		tempDB = tempDB.Where("query_charts.city = ?", city)
	}

	// Search the components
	if searchByIndex != "" {
		tempDB = tempDB.Where("components.index LIKE ?", "%"+searchByIndex+"%")
	}
	if searchByName != "" {
		tempDB = tempDB.Where("components.name LIKE ?", "%"+searchByName+"%")
	}

	// Filter the components
	if filterBy != "" && filterValue != "" && slices.Contains(allColumns,filterBy){
		var filterByCol string
		if slices.Contains(componentsColumn,filterBy){
			filterByCol = "components"
		}

		if slices.Contains(queryChartsColumn,filterBy){
			filterByCol = "query_charts"
		}

		switch filterMode {
		case "eq": // equals
			tempDB = tempDB.Where(filterByCol + ".\"?\" = ?", gorm.Expr(filterBy), filterValue)
		case "ne": // not equals
			tempDB = tempDB.Where(filterByCol + ".\"?\" <> ?", gorm.Expr(filterBy), filterValue)
		case "gt": // greater than
			tempDB = tempDB.Where(filterByCol + ".\"?\" > ?", gorm.Expr(filterBy), filterValue)
		case "lt": // less than
			tempDB = tempDB.Where(filterByCol + ".\"?\" < ?", gorm.Expr(filterBy), filterValue)
		case "in": // value in array
			tempDB = tempDB.Where(filterByCol + ".\"?\" IN ?", gorm.Expr(filterBy), filterValue)
		default: // Default to eq
			tempDB = tempDB.Where(filterByCol + ".\"?\" = ?", gorm.Expr(filterBy), filterValue)
		}
	}

	tempDB.Count(&resultNum)

	// Sort the components
	if sortOrder != nil {
		tempDB = tempDB.Order(*sortOrder)
	}

	// Paginate the components
	if pageSize > 0 {
		tempDB = tempDB.Limit(pageSize)
		if pageNum > 0 {
			tempDB = tempDB.Offset((pageNum - 1) * pageSize)
		}
	}

	err = tempDB.Find(&components).Error
	if err != nil {
		return components, 0, 0, err
	}

	return components, totalComponents, resultNum, nil
}

func GetComponentByID(id int, city string) (component CityComponent, err error) {
	tempDB := createTempComponentDB()
	err = tempDB.Where("components.id = ?", id).Where("query_charts.city = ?", city).First(&component).Error
	if err != nil {
		return component, err
	}
	return component, nil
}

func GetComponentByIndexAndCity(index string, city string) (component CityComponent, err error) {
	tempDB := createTempComponentDB()
	err = tempDB.Where("components.index = ?", index).Where("query_charts.city = ?", city).First(&component).Error
	if err != nil {
		return component, err
	}
	return component, nil
}

func GetComponentByIDAll(id int) (component []CityComponent, err error) {
	tempDB := createTempComponentDB()
	err = tempDB.Where("components.id = ?", id).Find(&component).Error
	if err != nil {
		return component, err
	}
	return component, nil
}	

func GetComponentByQueryVector(queryString string, limit int, scoreThreshold float64) (component []CityComponentScore, err error) {
	vector, err := GenVector(queryString)
	if err != nil {
		return component, err
	}

	result, err := queryQdrant(vector, limit, scoreThreshold)
	if err != nil {
		return component, err
	}

	points := result.Result.Points

	var queryOutput []map[string]interface{}
	for _, p := range points {
		payload := p.Payload
		roundedScore := math.Round(p.Score*10000) / 10000

		entry := map[string]interface{}{
			"id":    payload["id"],
			"index": payload["index"],
			"name":  payload["name"],
			"city":  payload["city"],
			"score": roundedScore,
		}

		queryOutput = append(queryOutput, entry)
	}

	for _, item := range queryOutput {
		c := CityComponentScore{}
		
		// Safe conversion for ID
		if idVal, ok := item["id"]; ok {
			switch v := idVal.(type) {
			case float64:
				c.ID = int64(v)
			case string:
				c.ID, _ = strconv.ParseInt(v, 10, 64)
			case int:
				c.ID = int64(v)
			case int64:
				c.ID = v
			}
		}

		// Safe conversion for Index
		if indexVal, ok := item["index"]; ok {
			c.Index = fmt.Sprintf("%v", indexVal)
		}

		// Safe conversion for Name
		if nameVal, ok := item["name"]; ok {
			c.Name = fmt.Sprintf("%v", nameVal)
		}

		// Safe conversion for City
		if cityVal, ok := item["city"]; ok {
			c.City = fmt.Sprintf("%v", cityVal)
		}

		// Safe conversion for Score
		if scoreVal, ok := item["score"]; ok {
			if s, ok := scoreVal.(float64); ok {
				c.Score = s
			}
		}

		component = append(component, c)
	}

	return component, nil
}


func CreateComponent(index string, name string, city string, historyConfig json.RawMessage, mapFilter json.RawMessage, timeFrom string, timeTo *string, updateFreq *int64, updateFreqUnit string, source string, shortDesc string, longDesc string, useCase string, links pq.StringArray, contributors pq.StringArray) (cityComponent CityComponent, err error) {
    // component := Component{
	// 	Index:			 index,
    //     Name:            name,
    //     // HistoryConfig:   historyConfig,
    //     // MapFilter:       mapFilter,
    //     // TimeFrom:        timeFrom,
    //     // TimeTo:          timeTo,
    //     // UpdateFreq:      updateFreq,
    //     // UpdateFreqUnit:  updateFreqUnit,
    //     // Source:          source,
    //     // ShortDesc:       shortDesc,
    //     // LongDesc:        longDesc,
    //     // UseCase:         useCase,
    //     // Links:           links,
    //     // Contributors:    contributors,
    //     // CreatedAt:       time.Now(),
    //     // UpdatedAt:       time.Now(),
    // }

	// queryCharts := QueryCharts{
	// 	City: city,
	// 	HistoryConfig: historyConfig, 
	// 	MapFilter: mapFilter, 
	// 	TimeFrom: timeFrom, 
	// 	TimeTo: timeTo, 
	// 	UpdateFreq: updateFreq, 
	// 	UpdateFreqUnit: updateFreqUnit, 
	// 	Source: source, 
	// 	ShortDesc: shortDesc, 
	// 	LongDesc: longDesc, 
	// 	UseCase: useCase, 
	// 	Links: links, 
	// 	Contributors: contributors, 
	// 	CreatedAt: time.Now(),
	// 	UpdatedAt: time.Now(),
	// }

	// cityComponent = CityComponent{
	// 	Name: name,
	// 	City: city,
	// 	HistoryConfig: historyConfig, 
	// 	MapFilter: mapFilter, 
	// 	TimeFrom: timeFrom, 
	// 	TimeTo: timeTo, 
	// 	UpdateFreq: updateFreq, 
	// 	UpdateFreqUnit: updateFreqUnit, 
	// 	Source: source, 
	// 	ShortDesc: shortDesc, 
	// 	LongDesc: longDesc, 
	// 	UseCase: useCase, 
	// 	Links: links, 
	// 	Contributors: contributors,
	// 	CreatedAt: time.Now(),
	// 	UpdatedAt: time.Now(),
	// }

	// 建立 logic 還不確定，無法實作
	// 首先建立 components => 其次建立 query_charts ，但是 query_charts 有多個城市，不確定是一個建立還是同時建立

    // err = DBManager.Table("components").Create(&component).Error
    // if err != nil {
    //     return component, err
    // }

	// var tmp Component
	// err = DBManager.Table("components").Where("name = ?", name).First(&tmp).Error
	// if err != nil && errors.Is(err, gorm.ErrRecordNotFound){
	// 	err = DBManager.Table("components").Create(&component).Error
	// 	if err != nil {
	// 		return cityComponent, err
	// 	}	
	// }


	// err = DBManager.Table("query_charts").Create(&queryCharts).Error
    // if err != nil {
    //     return cityComponent, err
    // }

    return cityComponent, nil
}

func UpdateComponent(id int, city string, name string, historyConfig json.RawMessage, mapFilter json.RawMessage, timeFrom string, timeTo *string, updateFreq *int64, updateFreqUnit string, source string, shortDesc string, longDesc string, useCase string, links pq.StringArray, contributors pq.StringArray, enableAiSummary bool) (cityComponent CityComponent, err error) {
	component := Component{
		Name: name, 
		// HistoryConfig: historyConfig, 
		// MapFilter: mapFilter, 
		// TimeFrom: timeFrom, 
		// TimeTo: timeTo, 
		// UpdateFreq: updateFreq, 
		// UpdateFreqUnit: updateFreqUnit, 
		// Source: source, 
		// ShortDesc: shortDesc, 
		// LongDesc: longDesc, 
		// UseCase: useCase, 
		// Links: links, 
		// Contributors: contributors, 
		// UpdatedAt: time.Now()
	}

	queryCharts := QueryCharts{
		City: city,
		HistoryConfig: historyConfig, 
		MapFilter: mapFilter, 
		TimeFrom: timeFrom, 
		TimeTo: timeTo, 
		UpdateFreq: updateFreq, 
		UpdateFreqUnit: updateFreqUnit, 
		Source: source, 
		ShortDesc: shortDesc, 
		LongDesc: longDesc, 
		UseCase: useCase, 
		Links: links, 
		Contributors: contributors, 
		EnableAiSummary: enableAiSummary,
		UpdatedAt: time.Now(),
	}

	cityComponent = CityComponent{
		Name: name,
		City: city,
		HistoryConfig: historyConfig, 
		MapFilter: mapFilter, 
		TimeFrom: timeFrom, 
		TimeTo: timeTo, 
		UpdateFreq: updateFreq, 
		UpdateFreqUnit: updateFreqUnit, 
		Source: source, 
		ShortDesc: shortDesc, 
		LongDesc: longDesc, 
		UseCase: useCase, 
		Links: links, 
		Contributors: contributors, 
		EnableAiSummary: enableAiSummary,
		UpdatedAt: time.Now(),
	}

	
	var tmp Component
	err = DBManager.Table("components").Where("id = ?", id).First(&tmp).Error
	if err != nil{
		return cityComponent, err
	}

	err = DBManager.Table("components").Where("id = ?", id).Updates(&component).Error
	if err != nil {
		return cityComponent, err
	}

	err = DBManager.Table("query_charts").
		Where("index = ?", tmp.Index).
		Where("city = ?", city).
		Select(
			"history_config",
			"map_filter",
			"time_from",
			"time_to",
			"update_freq",
			"update_freq_unit",
			"source",
			"short_desc",
			"long_desc",
			"use_case",
			"links",
			"contributors",
			"enable_ai_summary",
			"updated_at",
		).
		Updates(&queryCharts).Error
	if err != nil {
		return cityComponent, err
	}

	err = DBManager.Table("components").Select("*").Joins("LEFT Join query_charts ON components.index = query_charts.index").Where("components.id = ?", id).Where("query_charts.city = ?", city).First(&cityComponent).Error
	if err != nil {
		return cityComponent, err
	}
	return cityComponent, nil
}

func UpdateComponentChartConfig(index string, color pq.StringArray, types pq.StringArray, unit string) (chartConfig ComponentChart, err error) {
	chartConfig = ComponentChart{Color: color, Types: types, Unit: unit}

	err = DBManager.Table("component_charts").Where("index = ?", index).Updates(&chartConfig).Error
	if err != nil {
		return chartConfig, err
	}

	err = DBManager.Where("index = ?", index).First(&chartConfig).Error
	if err != nil {
		return chartConfig, err
	}
	return chartConfig, nil
}

func UpdateComponentMapConfig(id int, index string, title string, mapType string, source string, size *string, icon *string, paint *json.RawMessage, property *json.RawMessage) (mapConfig ComponentMap, err error) {
	mapConfig = ComponentMap{Index: index, Title: title, Type: mapType, Source: source, Size: size, Icon: icon, Paint: paint, Property: property}

	err = DBManager.Table("component_maps").Where("id = ?", id).Updates(&mapConfig).Error
	if err != nil {
		return mapConfig, err
	}

	err = DBManager.Where("id = ?", id).First(&mapConfig).Error
	if err != nil {
		return mapConfig, err
	}
	return mapConfig, nil
}

func DeleteComponent(id int, index string, mapConfigIDs pq.Int64Array) (deleteChartStatus bool, deleteMapStatus bool, err error) {
	// 1. Delete component config
	err = DBManager.Table("components").Where("id = ?", id).Delete(Component{}).Error
	if err != nil {
		return false, false, err
	}

	// 2. Delete the chart config
	err = DBManager.Table("component_charts").Where("index = ?", index).Delete(ComponentChart{}).Error
	if err != nil {
		return false, false, err
	}

	// 3. Loop through mapconfigIds if it exists and delete the map config if no other components are using it
	if len(mapConfigIDs) > 0 {
		for _, mapConfigID := range mapConfigIDs {
			var mapConfigCount int64
			DBManager.Table("components").Where("map_config_ids @> ARRAY[?]::integer[]", mapConfigID).Count(&mapConfigCount)
			if mapConfigCount == 0 {
				err = DBManager.Table("component_maps").Where("id = ?", mapConfigID).Delete(ComponentMap{}).Error
			}
		}
	}
	if err != nil {
		return true, false, err
	}

	return true, true, nil
}

//
//  TemperatureHistoryManager.swift
//  SmartHeat
//
//  Telemetry history and statistical calculations for Room & Exhaust temperatures.
//  Provides 24h day curves, 7-day trends, and 30-day monthly averages for Swift Charts.
//

import Foundation
import SwiftUI
import Combine

public struct TemperaturePoint: Identifiable, Codable, Equatable {
    public let id: UUID
    public let date: Date
    public let temperature: Double
    
    public init(id: UUID = UUID(), date: Date, temperature: Double) {
        self.id = id
        self.date = date
        self.temperature = temperature
    }
}

@MainActor
public class TemperatureHistoryManager: ObservableObject {
    public static let shared = TemperatureHistoryManager()
    
    @Published public var roomTempHistory: [TemperaturePoint] = []
    @Published public var exhaustTempHistory: [TemperaturePoint] = []
    @Published public var isHomeAssistantBacked: Bool = false
    @Published public var lastHASyncDate: Date? = nil
    
    private let roomHistoryKey = "smartheat_room_temp_history"
    private let exhaustHistoryKey = "smartheat_exhaust_temp_history"
    private var lastRecordedDate: Date = .distantPast
    private let fileQueue = DispatchQueue(label: "de.marius.smartheat.historyQueue", qos: .utility)
    
    private var roomHistoryFileURL: URL? {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first?
            .appendingPathComponent("smartheat_room_history.json")
    }
    
    private var exhaustHistoryFileURL: URL? {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first?
            .appendingPathComponent("smartheat_exhaust_history.json")
    }
    
    public init() {
        loadHistory()
    }
    
    /// Replaces/merges synthetic or partial local data with 24/7 verified database history from Home Assistant
    public func updateWithHomeAssistantData(roomPoints: [TemperaturePoint], exhaustPoints: [TemperaturePoint]) {
        guard !roomPoints.isEmpty || !exhaustPoints.isEmpty else { return }
        
        if !roomPoints.isEmpty {
            self.roomTempHistory = roomPoints
        }
        if !exhaustPoints.isEmpty {
            self.exhaustTempHistory = exhaustPoints
        }
        
        self.isHomeAssistantBacked = true
        self.lastHASyncDate = Date()
        saveHistory()
    }
    
    // MARK: - Filtered Series for Room Temp
    
    public var todayRoomPoints: [TemperaturePoint] {
        let calendar = Calendar.current
        let startOfDay = calendar.startOfDay(for: Date())
        let points = roomTempHistory.filter { $0.date >= startOfDay }
        return points.isEmpty ? roomTempHistory.suffix(24) : points
    }
    
    public var last7DaysRoomPoints: [TemperaturePoint] {
        let calendar = Calendar.current
        let sevenDaysAgo = calendar.date(byAdding: .day, value: -7, to: Date()) ?? Date()
        let points = roomTempHistory.filter { $0.date >= sevenDaysAgo }
        return points.isEmpty ? roomTempHistory : points
    }
    
    public var last30DaysRoomPoints: [TemperaturePoint] {
        let calendar = Calendar.current
        let thirtyDaysAgo = calendar.date(byAdding: .day, value: -30, to: Date()) ?? Date()
        let points = roomTempHistory.filter { $0.date >= thirtyDaysAgo }
        return points.isEmpty ? roomTempHistory : points
    }
    
    // MARK: - Room Temperature Statistics
    
    public var todayRoomAvg: Double {
        let pts = todayRoomPoints
        guard !pts.isEmpty else { return 21.4 }
        return pts.map(\.temperature).reduce(0.0, +) / Double(pts.count)
    }
    
    public var last7DaysRoomAvg: Double {
        let pts = last7DaysRoomPoints
        guard !pts.isEmpty else { return 21.2 }
        return pts.map(\.temperature).reduce(0.0, +) / Double(pts.count)
    }
    
    public var monthlyRoomAvg: Double {
        let pts = last30DaysRoomPoints
        guard !pts.isEmpty else { return 21.3 }
        return pts.map(\.temperature).reduce(0.0, +) / Double(pts.count)
    }
    
    public var todayRoomMin: Double {
        let pts = todayRoomPoints
        guard !pts.isEmpty else { return 0.0 }
        return pts.map(\.temperature).min() ?? 0.0
    }
    
    public var todayRoomMax: Double {
        let pts = todayRoomPoints
        guard !pts.isEmpty else { return 0.0 }
        return pts.map(\.temperature).max() ?? 0.0
    }
    
    // MARK: - Filtered Series for Exhaust Temp
    
    public var todayExhaustPoints: [TemperaturePoint] {
        let calendar = Calendar.current
        let startOfDay = calendar.startOfDay(for: Date())
        let points = exhaustTempHistory.filter { $0.date >= startOfDay }
        return points.isEmpty ? exhaustTempHistory.suffix(24) : points
    }
    
    public var last7DaysExhaustPoints: [TemperaturePoint] {
        let calendar = Calendar.current
        let sevenDaysAgo = calendar.date(byAdding: .day, value: -7, to: Date()) ?? Date()
        let points = exhaustTempHistory.filter { $0.date >= sevenDaysAgo }
        return points.isEmpty ? exhaustTempHistory : points
    }
    
    public var exhaustPeakToday: Double {
        let pts = todayExhaustPoints
        guard !pts.isEmpty else { return 0.0 }
        return pts.map(\.temperature).max() ?? 0.0
    }
    
    public var exhaustOperatingAvg: Double {
        let active = todayExhaustPoints.filter { $0.temperature >= 60.0 }
        guard !active.isEmpty else { return 0.0 }
        return active.map(\.temperature).reduce(0.0, +) / Double(active.count)
    }
    
    // MARK: - Telemetry Recording
    
    public func recordTelemetry(roomTemp: Double, exhaustTemp: Double) {
        let now = Date()
        // Record at most once every 60 seconds to avoid bloating
        guard now.timeIntervalSince(lastRecordedDate) >= 60.0 else { return }
        lastRecordedDate = now
        
        if roomTemp > 5.0 && roomTemp < 45.0 {
            roomTempHistory.append(TemperaturePoint(date: now, temperature: roomTemp))
            trimHistory(&roomTempHistory)
        }
        
        if exhaustTemp >= 10.0 && exhaustTemp < 350.0 {
            exhaustTempHistory.append(TemperaturePoint(date: now, temperature: exhaustTemp))
            trimHistory(&exhaustTempHistory)
        }
        
        saveHistory()
    }
    
    private func trimHistory(_ history: inout [TemperaturePoint]) {
        let calendar = Calendar.current
        if let limitDate = calendar.date(byAdding: .day, value: -32, to: Date()) {
            history.removeAll { $0.date < limitDate }
        }
    }
    
    // MARK: - Persistence (Off-Main-Thread File Storage)
    
    private func saveHistory() {
        let roomSnapshot = self.roomTempHistory
        let exhaustSnapshot = self.exhaustTempHistory
        let roomURL = self.roomHistoryFileURL
        let exhaustURL = self.exhaustHistoryFileURL
        
        fileQueue.async {
            if let roomURL = roomURL, let data = try? JSONEncoder().encode(roomSnapshot) {
                try? FileManager.default.createDirectory(at: roomURL.deletingLastPathComponent(), withIntermediateDirectories: true)
                try? data.write(to: roomURL, options: .atomic)
            }
            if let exhaustURL = exhaustURL, let data = try? JSONEncoder().encode(exhaustSnapshot) {
                try? FileManager.default.createDirectory(at: exhaustURL.deletingLastPathComponent(), withIntermediateDirectories: true)
                try? data.write(to: exhaustURL, options: .atomic)
            }
        }
    }
    
    private func loadHistory() {
        // Migration: Einmaliges Säubern alter synthetischer Demodaten
        if UserDefaults.standard.bool(forKey: "purged_synthetic_mock_history_v1") == false {
            UserDefaults.standard.set(true, forKey: "purged_synthetic_mock_history_v1")
            UserDefaults.standard.removeObject(forKey: roomHistoryKey)
            UserDefaults.standard.removeObject(forKey: exhaustHistoryKey)
            if let rUrl = roomHistoryFileURL { try? FileManager.default.removeItem(at: rUrl) }
            if let eUrl = exhaustHistoryFileURL { try? FileManager.default.removeItem(at: eUrl) }
            self.roomTempHistory = []
            self.exhaustTempHistory = []
            return
        }
        
        // 1. Primär: Datei-basierter Cache
        if let url = roomHistoryFileURL, let data = try? Data(contentsOf: url),
           let points = try? JSONDecoder().decode([TemperaturePoint].self, from: data), !points.isEmpty {
            self.roomTempHistory = points
        } else if let roomData = UserDefaults.standard.data(forKey: roomHistoryKey),
                  let points = try? JSONDecoder().decode([TemperaturePoint].self, from: roomData), !points.isEmpty {
            // Migration von UserDefaults zur Entlastung von cfprefsd
            self.roomTempHistory = points
            UserDefaults.standard.removeObject(forKey: roomHistoryKey)
        }
        
        if let url = exhaustHistoryFileURL, let data = try? Data(contentsOf: url),
           let points = try? JSONDecoder().decode([TemperaturePoint].self, from: data), !points.isEmpty {
            self.exhaustTempHistory = points
        } else if let exhaustData = UserDefaults.standard.data(forKey: exhaustHistoryKey),
                  let points = try? JSONDecoder().decode([TemperaturePoint].self, from: exhaustData), !points.isEmpty {
            // Migration von UserDefaults zur Entlastung von cfprefsd
            self.exhaustTempHistory = points
            UserDefaults.standard.removeObject(forKey: exhaustHistoryKey)
        }
    }
}
